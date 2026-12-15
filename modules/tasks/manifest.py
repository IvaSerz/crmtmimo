from core.contracts import Manifest

TASKS = Manifest(
    "tasks", "1.3.0", (("core", ">=0.12,<1"),),
    permissions=("tasks.read", "tasks.create", "tasks.submit", "tasks.review", "tasks.accept",
                 "tasks.metrics"),
    capabilities=("tasks.acceptances", "accepted_count"),
    navigation=(("Задачи", "tasks.read"),),
)
