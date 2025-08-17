
# Veo3 Pro (Deployable, Open Source)

A production-friendly, **deployable** Veo3-style generator:
- **SDXL** (text→image / prompt adherence)
- **SVD** (img2vid animation)
- **AudioGen** (music/ambience per scene)
- **TTS narration** (offline via pyttsx3) + **SRT** (optional burned-in subtitles)
- **Style presets** (cinematic, photoreal, anime, etc.)
- **Upscale 2× (ffmpeg lanczos)** and **frame interpolation** to **60 FPS**
- **Multi-scene editor** (duration/FPS/steps/guidance/resolution per scene)
- **Docker + docker-compose** (GPU-ready), Nginx proxy at `/api`
- **Cloud helpers**: AWS cloud-init, RunPod notes
- **MIT license**, no software limits; usage bounded only by your hardware.

## Deploy (GPU)
```bash
docker compose build
docker compose up -d
# open http://localhost:8080
```

### Model caching
First run downloads weights to `./hf-cache` (mounted volume).

## Local dev (no Docker)
- `pip install -r backend/requirements.txt`
- `uvicorn generator.main:app --host 0.0.0.0 --port 8000`
- `cd frontend && npm install && npm run dev` (change API base to http://localhost:8000 if not behind nginx)

## Tips for High Quality
- Use a **precise prompt** + pick a **style preset**.
- Increase **steps** (40–60) and **guidance** (6–9) for SDXL.
- Choose 16:9 sizes (e.g., **768×432**, **1024×576**); use **upscale 2×** for pseudo-1080p on capable GPUs.
- **target_fps=60** + interpolation gives smoother motion (GPU/CPU time increases).
- Provide a **reference image** for consistency via img2img refinement.

## Narration & Subtitles
- Add `narration_text` per scene to synthesize offline speech (pyttsx3).  
- Enable **burn_subtitles** to render SRT into the video.

## Notes
- Some upstream model licenses are research-friendly; check model cards before commercial use. You can swap models with fully permissive ones if needed.
