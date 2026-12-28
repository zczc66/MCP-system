"""Local performance control only. No authentication or replay protection."""
import time
from itertools import count

from kit.contract import Auth, PROJECT, Request


class Placeholder:
    def __init__(self):
        self.ids = count(1)

    def seal(self, tool, payload):
        auth = Auth(1, "bob", int(time.time()), f"{next(self.ids):032x}", "0" * 64)
        return Request(tool, dict(payload), auth)


class FixedAccount:
    def verify(self, req):
        return "bob"

    def claim(self, user, req):
        pass


def allowed(user, tool, project_id):
    return project_id == PROJECT
