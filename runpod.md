
# RunPod Quick Start
1. Create a GPU pod with the **Docker** template and enable the **container runtime** with NVIDIA.
2. Upload this repository to the pod (or mount a volume).
3. Build and run:
   ```bash
   docker compose build
   docker compose up -d
   ```
4. Open the served port (8080) in RunPod and visit the public URL.
