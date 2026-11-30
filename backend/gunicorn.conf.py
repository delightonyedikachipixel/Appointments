import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get('WEB_CONCURRENCY', '3'))
timeout = int(os.environ.get('GUNICORN_TIMEOUT', '30'))
accesslog = '-'
errorlog = '-'
worker_tmp_dir = '/dev/shm'
