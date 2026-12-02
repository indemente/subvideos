import os
import shutil
import subprocess
import tempfile
from pathlib import Path
import gradio as gr
from pywhispercpp.model import Model

MODELO_WHISPER = "tiny"  # Usa ~273 MB de RAM (ideal para el límite de 512 MB de Render)
_modelo = None
CARPETAS_TEMP = []


def obtener_modelo() -> Model:
    global _modelo
    if _modelo is None:
        _modelo = Model(MODELO_WHISPER, print_realtime=False, print_progress=False)
    return _modelo


def limpiar_temporales():
    """Conserva solo las últimas 2 tareas para no ocupar disco ni memoria."""
    while len(CARPETAS_TEMP) > 2:
        vieja = CARPETAS_TEMP.pop(0)
        shutil.rmtree(vieja, ignore_errors=True)


def formatear_tiempo_centisegundos(centisegundos: int) -> str:
    """Convierte las marcas de tiempo de whisper.cpp (centisegundos) a formato SRT."""
    total_ms = max(0, int(centisegundos * 10))
    horas, resto = divmod(total_ms, 3_600_000)
    minutos, resto = divmod(resto, 60_000)
    segs, ms = divmod(resto, 1000)
    return f"{horas:02d}:{minutos:02d}:{segs:02d},{ms:03d}"


def transcribir_local(ruta_video: Path, trabajo_dir: Path, ruta_srt: Path) -> None:
    """Extrae audio WAV mono a 16 kHz y lo transcribe en español con whisper.cpp."""
    audio_wav = trabajo_dir / "audio_16k.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(ruta_video),
            "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
            str(audio_wav),
        ],
        check=True,
    )

    try:
        modelo = obtener_modelo()
        segmentos = modelo.transcribe(str(audio_wav), language="es")
        with open(ruta_srt, "w", encoding="utf-8") as f:
            for i, seg in enumerate(segmentos, start=1):
                inicio = formatear_tiempo_centisegundos(seg.t0)
                fin = formatear_tiempo_centisegundos(seg.t1)
                texto = seg.text.strip()
                if texto:
                    f.write(f"{i}\n{inicio} --> {fin}\n{texto}\n\n")
    finally:
        audio_wav.unlink(missing_ok=True)


def procesar_video(
    video,
    poner_subtitulos: bool,
    silenciar: bool,
    amplificar_sonido: bool,
    porcentaje_volumen: int,
):
    if not video:
        raise gr.Error("Por favor, sube primero un archivo de video.")

    limpiar_temporales()

    ruta_origen = Path(video["name"] if isinstance(video, dict) else video)
    trabajo_dir = Path(tempfile.mkdtemp(prefix="vid_"))
    CARPETAS_TEMP.append(trabajo_dir)

    extension = ruta_origen.suffix.lower() or ".mp4"
    nombre_base = ruta_origen.stem or "video"
    entrada_local = trabajo_dir / f"entrada{extension}"
    shutil.copy2(ruta_origen, entrada_local)

    nombre_salida = f"{nombre_base}_final.mp4"
    ruta_salida = trabajo_dir / nombre_salida
    ruta_srt = trabajo_dir / "subtitulos.srt"

    if poner_subtitulos:
        transcribir_local(entrada_local, trabajo_dir, ruta_srt)

    comando = ["ffmpeg", "-y", "-i", entrada_local.name]

    if poner_subtitulos:
        estilo_sub = (
            "FontName=DejaVu Sans,FontSize=22,"
            "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
            "BorderStyle=1,Outline=2,Shadow=1,MarginV=25"
        )
        comando += [
            "-vf", f"subtitles={ruta_srt.name}:force_style='{estilo_sub}'",
            "-c:v", "libx264", "-crf", "22", "-preset", "ultrafast",
        ]
    elif extension == ".mp4":
        comando += ["-c:v", "copy"]
    else:
        comando += ["-c:v", "libx264", "-crf", "22", "-preset", "ultrafast"]

    if silenciar:
        comando += ["-af", "volume=0", "-c:a", "aac", "-b:a", "128k"]
    else:
        filtros = []
        if amplificar_sonido:
            filtros.append("dynaudnorm=f=150:g=15")
        if porcentaje_volumen != 100:
            factor = porcentaje_volumen / 100.0
            filtros.append(f"volume={factor:.2f}")
        if amplificar_sonido or porcentaje_volumen > 100:
            filtros.append("alimiter=limit=0.95")

        if filtros:
            comando += ["-af", ",".join(filtros), "-c:a", "aac", "-b:a", "192k"]
        elif extension == ".mp4":
            comando += ["-c:a", "copy"]
        else:
            comando += ["-c:a", "aac", "-b:a", "192k"]

    comando.append(nombre_salida)

    try:
        subprocess.run(comando, cwd=str(trabajo_dir), check=True)
    finally:
        entrada_local.unlink(missing_ok=True)
        ruta_srt.unlink(missing_ok=True)

    return str(ruta_salida)


def alternar_controles_audio(silenciar: bool):
    return (
        gr.update(interactive=not silenciar),
        gr.update(interactive=not silenciar),
    )


with gr.Blocks(title="Editor y Transcriptor de Video") as demo:
    gr.Markdown("## Transcriptor y Control de Audio de Video")

    with gr.Row():
        with gr.Column():
            entrada_video = gr.Video(label="1. Sube tu video (MP4, MOV, MKV, AVI, WebM)")
            chk_subtitulos = gr.Checkbox(
                label="Transcribir y pegar subtítulos en español dentro del video",
                value=True,
            )
            chk_silenciar = gr.Checkbox(
                label="Silenciar video por completo (0 %)",
                value=False,
            )
            chk_amplificar = gr.Checkbox(
                label="Amplificar sonido (nivelación inteligente para voces bajas)",
                value=False,
            )
            slider_volumen = gr.Slider(
                minimum=10,
                maximum=400,
                step=10,
                value=100,
                label="Volumen (%) — Menos de 100 % disminuye, más de 100 % aumenta",
            )
            btn_procesar = gr.Button("Procesar Video", variant="primary")

        with gr.Column():
            salida_video = gr.Video(label="Video final (con audio editado y subtítulos unidos)")

    chk_silenciar.change(
        fn=alternar_controles_audio,
        inputs=[chk_silenciar],
        outputs=[chk_amplificar, slider_volumen],
    )

    btn_procesar.click(
        fn=procesar_video,
        inputs=[
            entrada_video,
            chk_subtitulos,
            chk_silenciar,
            chk_amplificar,
            slider_volumen,
        ],
        outputs=[salida_video],
    )

if __name__ == "__main__":
    puerto = int(os.environ.get("PORT", 10000))
    demo.launch(server_name="0.0.0.0", server_port=puerto)
