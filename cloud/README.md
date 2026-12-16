# Optional Cloud GPU Separator (Modal)

Tabify runs **100% locally on your PC by default**. If you want Studio (`BS-RoFormer + hdemucs_mmi`) separation in **~8–12 seconds** instead of ~3–4 minutes on CPU, you can optionally deploy this worker to Modal's serverless GPU:

## Setup

1. Install & authenticate Modal:
   ```powershell
   pip install modal
   modal setup
   ```
2. Deploy the GPU separator:
   ```powershell
   modal deploy cloud/modal_separator.py
   ```
3. Copy the printed `fastapi_app` URL and set it before launching Tabify:
   ```powershell
   $env:TABIFY_CLOUD_SEPARATOR_URL = "https://<your-workspace>--tabify-gpu-separator-fastapi-app.modal.run"
   .\start.ps1
   ```

Unset `$env:TABIFY_CLOUD_SEPARATOR_URL` anytime to return to 100% local CPU processing.
