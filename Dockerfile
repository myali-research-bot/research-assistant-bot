FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-writer poppler-utils tesseract-ocr tesseract-ocr-ara fonts-noto-core fonts-noto-ui-core fonts-kacst fonts-hosny-amiri && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
USER user
ENV HOME=/home/user PORT=7860
EXPOSE 7860
CMD ["python", "-u", "bot.py"]
