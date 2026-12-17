"""Optional external worker. Start after API initialization with the same storage and model settings."""

import os
from functools import lru_cache

from celery import Celery

from .cloud import Cloud
from .production import execute_unit
from .queueing import execute
from .storage import Store

celery = Celery("studio", broker=os.environ["MEDIA_REDIS_URL"])
celery.conf.update(
    task_ignore_result=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    task_serializer="json",
    accept_content=["json"],
    broker_transport_options={"socket_timeout": 5, "socket_connect_timeout": 5},
)


@lru_cache(maxsize=1)
def runtime():
    return Store(), Cloud()


@celery.task(name="studio.render")
def render(job_id: str):
    execute(*runtime(), job_id)


@celery.task(name="studio.produce")
def produce(unit_id: str):
    execute_unit(*runtime(), unit_id)
