from enum import Enum


class State(Enum):
    IDLE = "idle"
    EATING = "eating"
    THINKING = "thinking"
    HAPPY = "happy"
    ERROR = "error"
