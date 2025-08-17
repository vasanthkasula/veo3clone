
from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import uuid, subprocess, torch, os, time, json

# Optional TTS (offline pyttsx3)
try:
    import pyttsx3
    TTS_OK = True
except Exception as e:
    print("pyttsx3 unavailable:", e)
    TTS_OK = False

# Core models
try:
    from diffusers import StableVideoDiffusionPipeline, StableDiffusionXLImg2ImgPipeline, StableDiffusionXLPipeline
    from audiocraft.models import AudioGen
    from audiocraft.data.audio import audio_write
    MODELS_OK = True
except Exception as e:
    print("Model imports failed:", e)
    MODELS_OK = False

app = FastAPI(title="Veo3 Pro Deployable")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS: Dict[str, Dict[str, Any]] = {}
EXECUTOR = ThreadPoolExecutor(max_workers=int(os.getenv("MAX_WORKERS", "1")))
MODELS: Dict[str, Any] = {}

STYLE_PRESETS = {
    "cinematic": "cinematic, 35mm film, shallow depth of field, dramatic lighting, volumetric light, bokeh",
    "photoreal": "ultra-detailed, photorealistic, natural lighting, high dynamic range, 85mm lens",
    "anime": "anime style, clean lineart, cel shading, vibrant colors, Studio Ghibli mood",
    "digital_art": "digital art, highly detailed, artstation trending, concept art, matte painting",
    "noir": "black and white, film noir, high contrast, moody lighting, grain"
}

def device():
    return "cuda" if torch.cuda.is_available() else "cpu"

def load_models():
    if MODELS or not MODELS_OK:
        return
    dtype = torch.float16 if torch.cuda.is_available() else torch.float32
    print("Loading SDXL base/refiner + SVD + AudioGen...")
    sdxl = StableDiffusionXLPipeline.from_pretrained(
        "stabilityai/stable-diffusion-xl-base-1.0", torch_dtype=dtype
    ).to(device())
    sdxl_i2i = StableDiffusionXLImg2ImgPipeline.from_pretrained(
        "stabilityai/stable-diffusion-xl-refiner-1.0", torch_dtype=dtype
    ).to(device())
    svd = StableVideoDiffusionPipeline.from_pretrained(
        "stabilityai/stable-video-diffusion-img2vid", torch_dtype=dtype
    ).to(device())
    ag = AudioGen.get_pretrained('facebook/audiogen-medium')
    ag.set_generation_params(duration=12)
    MODELS.update({"sdxl": sdxl, "sdxl_i2i": sdxl_i2i, "svd": svd, "audiogen": ag})

class Scene(BaseModel):
    prompt: str
    negative_prompt: Optional[str] = "blurry, low quality, distorted, bad anatomy, oversaturated, artifacts"
    style: Optional[str] = None   # key from STYLE_PRESETS
    image_path: Optional[str] = None
    duration: int = 12
    fps: int = 24
    target_fps: int = 60
    width: int = 768
    height: int = 432
    steps: int = 40
    guidance: float = 7.5
    upscale_factor: int = 1       # 1 or 2 (ffmpeg lanczos)
    narration_text: Optional[str] = None
    burn_subtitles: bool = False

class GenerateRequest(BaseModel):
    scenes: List[Scene]

@app.get("/presets")
def presets():
    return STYLE_PRESETS

def run_cmd(cmd: list):
    subprocess.run(cmd, check=True)

def write_srt(path: Path, text: str, start: float, duration: float):
    # Simple single-chunk SRT
    end = start + duration
    def fmt(t):
        h = int(t//3600); m=int((t%3600)//60); s=int(t%60); ms=int((t*1000)%1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
    srt = f"1\n{fmt(start)} --> {fmt(end)}\n{text}\n"
    path.write_text(srt, encoding="utf-8")

def tts_to_wav(text: str, out_wav: Path):
    if not text:
        return None
    if not TTS_OK:
        print("TTS not available; skipping narration.")
        return None
    engine = pyttsx3.init()
    engine.setProperty('rate', 175)
    engine.setProperty('volume', 1.0)
    # pyttsx3 saves via temporary callback; simplest is runAndWait with file name if driver supports
    # Fallback: use say + save_to_file
    engine.save_to_file(text, str(out_wav))
    engine.runAndWait()
    return str(out_wav)

def ffmpeg_concat(videos: List[str], out_path: Path):
    tmp = out_path.parent / "concat.txt"
    with open(tmp, "w") as f:
        for v in videos:
            f.write(f"file '{v}'\n")
    run_cmd(["ffmpeg","-y","-f","concat","-safe","0","-i",str(tmp),"-c","copy",str(out_path)])

def run_job(job_id: str, scenes: List[Scene]):
    out_dir = Path("backend/outputs") / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        JOBS[job_id]["status"] = "initializing"
        load_models()
        if not MODELS_OK:
            raise RuntimeError("Models not available. Check README for setup.")
        sdxl = MODELS["sdxl"]; sdxl_i2i = MODELS["sdxl_i2i"]; svd = MODELS["svd"]; ag = MODELS["audiogen"]

        video_segments = []
        audio_segments = []

        cur_time = 0.0
        for i, sc in enumerate(scenes):
            JOBS[job_id]["status"] = f"scene {i+1}/{len(scenes)}: keyframe"
            # Merge style preset
            prompt = sc.prompt
            if sc.style and sc.style in STYLE_PRESETS:
                prompt = f"{prompt}, {STYLE_PRESETS[sc.style]}"

            keyframe_path = out_dir / f"key_{i}.png"
            if sc.image_path and Path(sc.image_path).exists():
                init = sdxl_i2i(
                    prompt=prompt,
                    image=sc.image_path,
                    strength=0.4,
                    num_inference_steps=sc.steps,
                    guidance_scale=sc.guidance,
                    negative_prompt=sc.negative_prompt
                ).images[0]
            else:
                init = sdxl(
                    prompt=prompt,
                    negative_prompt=sc.negative_prompt,
                    num_inference_steps=sc.steps,
                    guidance_scale=sc.guidance,
                    width=sc.width,
                    height=sc.height
                ).images[0]
            init.save(keyframe_path)

            JOBS[job_id]["status"] = f"scene {i+1}: animate"
            frames = svd(svd.load_image(str(keyframe_path)), decode_chunk_size=8, generator=torch.manual_seed(42)).frames
            svd_clip = out_dir / f"svd_{i}.mp4"
            svd.save_video(frames, str(svd_clip), fps=sc.fps)

            # Extend to target duration
            extended = out_dir / f"scene_{i}_base.mp4"
            run_cmd([
                "ffmpeg","-y","-stream_loop","-1","-i",str(svd_clip),
                "-t", str(sc.duration),
                "-c:v","libx264","-preset","faster","-crf","18","-pix_fmt","yuv420p",
                str(extended)
            ])

            # Optional upscale (2x)
            upscaled = out_dir / f"scene_{i}_up.mp4"
            if sc.upscale_factor and sc.upscale_factor > 1:
                run_cmd([
                    "ffmpeg","-y","-i",str(extended),
                    "-vf", f"scale=iw*{sc.upscale_factor}:ih*{sc.upscale_factor}:flags=lanczos",
                    "-c:v","libx264","-preset","faster","-crf","18","-pix_fmt","yuv420p",
                    str(upscaled)
                ])
            else:
                upscaled = extended

            # Frame interpolation to target_fps
            interp = out_dir / f"scene_{i}_interp.mp4"
            tfps = max(sc.fps, sc.target_fps or sc.fps)
            run_cmd([
                "ffmpeg","-y","-i",str(upscaled),
                "-vf", f"minterpolate=fps={tfps}",
                "-c:v","libx264","-preset","faster","-crf","18","-pix_fmt","yuv420p",
                str(interp)
            ])

            # Generate audio (music/ambience) + optional TTS narration
            JOBS[job_id]["status"] = f"scene {i+1}: audio"
            wav_music = out_dir / f"scene_{i}_music.wav"
            gen = ag.generate([prompt])
            audio_write(str(wav_music.with_suffix('')), gen[0].cpu(), ag.sample_rate, strategy="loudness")

            # Fix music length
            wav_music_fixed = out_dir / f"scene_{i}_music_fixed.wav"
            run_cmd(["ffmpeg","-y","-i",str(wav_music),"-t",str(sc.duration),"-af","apad=pad_dur=10",str(wav_music_fixed)])

            # Narration & subtitles
            narration_wav = None
            srt_file = None
            if sc.narration_text:
                srt_file = out_dir / f"scene_{i}.srt"
                write_srt(srt_file, sc.narration_text, 0, sc.duration)
                nar_path = out_dir / f"scene_{i}_tts.wav"
                tts_to_wav(sc.narration_text, nar_path)
                if nar_path.exists():
                    # make same length
                    nar_fixed = out_dir / f"scene_{i}_tts_fixed.wav"
                    run_cmd(["ffmpeg","-y","-i",str(nar_path),"-t",str(sc.duration),"-af","apad=pad_dur=10",str(nar_fixed)])
                    narration_wav = nar_fixed

            # Mix audio: music + narration (if available)
            mix_out = out_dir / f"scene_{i}_mix.wav"
            if narration_wav:
                run_cmd([
                    "ffmpeg","-y","-i",str(wav_music_fixed),"-i",str(narration_wav),
                    "-filter_complex","[0:a]volume=0.6[a0];[1:a]volume=1.0[a1];[a0][a1]amix=inputs=2:duration=longest",
                    str(mix_out)
                ])
            else:
                mix_out = wav_music_fixed

            # Optional burn-in subtitles
            final_scene = out_dir / f"scene_{i}.mp4"
            if sc.burn_subtitles and srt_file and srt_file.exists():
                run_cmd([
                    "ffmpeg","-y","-i",str(interp),
                    "-vf", f"subtitles='{str(srt_file)}'",
                    "-c:v","libx264","-preset","faster","-crf","18","-pix_fmt","yuv420p",
                    "-c:a","aac","-shortest","-i",str(mix_out),"-map","0:v:0","-map","1:a:0",
                    str(final_scene)
                ])
            else:
                # Just attach audio
                run_cmd([
                    "ffmpeg","-y","-i",str(interp),"-i",str(mix_out),
                    "-c:v","copy","-c:a","aac","-shortest",str(final_scene)
                ])

            video_segments.append(str(final_scene))
            audio_segments.append(str(mix_out))
            cur_time += sc.duration

            JOBS[job_id]["progress"] = (i+1)/len(scenes)

        JOBS[job_id]["status"] = "stitching"
        merged_video = out_dir / "video_merged.mp4"
        ffmpeg_concat(video_segments, merged_video)

        # Concatenate audio to match scenes
        audio_list = out_dir / "alist.txt"
        with open(audio_list, "w") as f:
            for a in audio_segments:
                f.write(f"file '{a}'\n")
        full_audio = out_dir / "audio_full.wav"
        run_cmd(["ffmpeg","-y","-f","concat","-safe","0","-i",str(audio_list),"-c","copy",str(full_audio)])

        JOBS[job_id]["status"] = "muxing"
        final_path = out_dir / "final.mp4"
        run_cmd(["ffmpeg","-y","-i",str(merged_video),"-i",str(full_audio),"-c:v","copy","-c:a","aac","-b:a","192k","-shortest",str(final_path)])

        JOBS[job_id]["status"] = "completed"
        JOBS[job_id]["result"] = str(final_path)
    except Exception as e:
        JOBS[job_id]["status"] = "failed"
        JOBS[job_id]["error"] = str(e)

@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    updir = Path("backend/uploads"); updir.mkdir(parents=True, exist_ok=True)
    dest = updir / f"{uuid.uuid4()}_{file.filename}"
    with open(dest, "wb") as f:
        f.write(await file.read())
    return {"path": str(dest)}

@app.post("/generate")
def generate(req: GenerateRequest):
    job_id = str(uuid.uuid4())
    JOBS[job_id] = {"status": "queued", "progress": 0.0, "scenes": [s.dict() for s in req.scenes]}
    EXECUTOR.submit(run_job, job_id, req.scenes)
    return {"job_id": job_id, "status": "queued"}

@app.get("/jobs/{job_id}")
def job(job_id: str):
    j = JOBS.get(job_id)
    if not j:
        raise HTTPException(status_code=404, detail="Job not found")
    return j

@app.get("/health")
def health():
    return {"status":"ok"}
