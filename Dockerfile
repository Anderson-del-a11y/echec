FROM python:3.12-slim
WORKDIR /app
COPY server.py rules.py /app/
ENV PYTHONUNBUFFERED=1
EXPOSE 5555
CMD ["python", "server.py"]
