"""Helper module imported by the fixture bot's main.py."""


def first_legal(observation):
    return observation["legal_moves"][0]
