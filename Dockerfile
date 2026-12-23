FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir pillow opencv-python-headless numpy rapidocr-onnxruntime
RUN mkdir -p /opt/ocr-models && python -c "import urllib.request; urllib.request.urlretrieve('https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.9.2/onnx/PP-OCRv5/rec/en_PP-OCRv5_rec_mobile.onnx', '/opt/ocr-models/en_PP-OCRv5_rec_mobile.onnx')"
COPY . /app
RUN mkdir -p /app/pages /app/output
EXPOSE 8080
CMD ["python", "server.py"]
