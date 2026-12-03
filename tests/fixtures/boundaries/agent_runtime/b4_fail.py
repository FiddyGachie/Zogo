# Fixture: B4 fail — uses eval, exec, __import__, importlib.import_module, subprocess
import importlib
import subprocess

def bad_eval():
    return eval("1 + 1")

def bad_exec():
    exec("x = 1")

def bad_import():
    return __import__("os")

def bad_importlib():
    return importlib.import_module("os")
