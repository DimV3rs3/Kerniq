"""Unit tests for UIA-layer logic that does not require a live desktop.

Live-desktop tests live in test_uia_notepad.py and are gated by CIE_UIA_TESTS=1.
"""

import pytest

from cie.perception import uia


def test_uia_available():
    assert uia.is_available() is True


def test_control_type_resolver():
    r = uia._ControlTypeResolver()
    assert isinstance(r.resolve("EditControl"), int)
    assert isinstance(r.resolve("ButtonControl"), int)
    assert r.resolve("NoSuchTypeXYZ") is None


class FakeControl:
    def __init__(self, name="", type_name="EditControl", automation_id="", class_name=""):
        self.Name = name
        self.ControlTypeName = type_name
        self.AutomationId = automation_id
        self.ClassName = class_name

    def GetChildren(self):
        return []


def test_matches_substring_name():
    c = FakeControl(name="Save changes?")
    assert uia._matches(c, {"name": "save"}, exact_name=False)
    assert not uia._matches(c, {"name": "xyz"}, exact_name=False)


def test_matches_exact_name():
    c = FakeControl(name="Open")
    assert uia._matches(c, {"name": "Open"}, exact_name=True)
    assert not uia._matches(c, {"name": "ope"}, exact_name=True)


def test_matches_control_type_string():
    c = FakeControl(type_name="ButtonControl")
    assert uia._matches(c, {"control_type": "ButtonControl"})
    assert uia._matches(c, {"control_type": "Button"})  # suffix-tolerant
    assert not uia._matches(c, {"control_type": "EditControl"})


def test_matches_automation_id():
    c = FakeControl(automation_id="submit")
    assert uia._matches(c, {"automation_id": "submit"})
    assert not uia._matches(c, {"automation_id": "cancel"})


def test_element_info_serialization():
    c = FakeControl(name="hello", type_name="EditControl", automation_id="a1", class_name="Edit")
    info = uia.element_info(c)
    assert info["name"] == "hello"
    assert info["control_type"] == "EditControl"
    assert info["automation_id"] == "a1"