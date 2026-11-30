from datetime import time

from django.utils import timezone


def to_minutes(t):
    return t.hour * 60 + t.minute


def from_minutes(minutes):
    return time(minutes // 60, minutes % 60)


def local(dt):
    return timezone.localtime(dt)
