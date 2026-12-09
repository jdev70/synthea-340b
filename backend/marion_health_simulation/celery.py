import os
from celery import Celery

# Set default Django settings module for celery command-line program
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')

app = Celery('marion_health_analytics')

# Using a string here means the worker doesn't have to serialize
# the configuration object to child processes.
app.config_from_object('django.conf:settings', namespace='CELERY')

# Automatically discover asynchronous task functions inside your registered apps
app.autodiscover_tasks()