FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py lang.py ./
COPY static static
COPY features features
ENV DATA_DIR=/data PORT=8080
EXPOSE 8080
CMD ["python", "app.py"]
