"""Install optional local visual matching without changing the host Outtake environment."""
import hashlib
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("TROOP_DATA", APP.parent / "projects" / "loop-troop"))
ROOT = Path(os.getenv("TROOP_VISION", DATA / "vision"))
URL = ("https://huggingface.co/Xenova/clip-vit-base-patch32/resolve/"
       "6b7c523703ae26e39be4b03774966f8571c7f523/")
FILES = {
    "tokenizer.json": "f7f3b7af117d467b58374797691a6438d3e6b9e9cef800dfd5dced7f697a90cd",
    "onnx/text_model_quantized.onnx": "73baab855d406190da9faa498cfedf65f15cf309f4cc7385b7b032e6d08e5c3a",
    "onnx/vision_model_quantized.onnx": "583fd1110a514667812fee7d684952aaf82a99b959760c8d7dca7e0ab9839299",
    "https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet/face_detection_yunet_2023mar.onnx": "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
}


def install_models():
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        target = ROOT / Path(name).name
        if target.is_file():
            with target.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() == expected:
                    continue
            raise ValueError(f"Unexpected file at {target}. Choose an empty TROOP_VISION directory.")
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            part = Path(tmp) / target.name
            urllib.request.urlretrieve(name if name.startswith("https://") else URL + name, part)
            with part.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                    raise ValueError(f"Checksum failed for {name}")
            part.replace(target)


if __name__ == "__main__":
    subprocess.run(["uv", "pip", "install", "--python", sys.executable, "--target",
                    str(APP / ".venv" / "vision"), "--only-binary", ":all:",
                    "numpy>=2,<3", "onnxruntime>=1.21,<2", "tokenizers>=0.21,<0.23"], check=True)
    install_models()
    print("Local shot matching is installed. Restart Peanut Gallery.")
