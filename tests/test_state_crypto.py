import base64
import json
import os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from modules.lib import KrosshairState


def test_encrypt_decrypt_round_trip():
    state = KrosshairState()
    state.dk = True
    state.medals = 5

    token = state.encrypt("password")

    receiver = KrosshairState()
    receiver.decrypt(token, "password")

    assert receiver.dk is True
    assert receiver.medals == 5
    assert receiver.known_sessions == {state.session_id: 1}


def test_decrypt_accepts_next_message_in_an_already_known_session():
    sender = KrosshairState()

    receiver = KrosshairState()
    receiver.decrypt(sender.encrypt("password"), "password")  # seq=1, establishes the session

    sender.dk = True
    receiver.decrypt(sender.encrypt("password"), "password")  # seq=2, same session

    assert receiver.dk is True
    assert receiver.known_sessions == {sender.session_id: 2}


def test_decrypt_rejects_replayed_older_message():
    sender = KrosshairState()

    older_token = sender.encrypt("password")  # seq=1, dk=False
    sender.dk = True
    newer_token = sender.encrypt("password")  # seq=2, dk=True

    receiver = KrosshairState()
    receiver.decrypt(newer_token, "password")
    assert receiver.dk is True
    assert receiver.known_sessions == {sender.session_id: 2}

    receiver.decrypt(older_token, "password")  # replay attempt
    assert receiver.dk is True  # unchanged - the replay was ignored
    assert receiver.known_sessions == {sender.session_id: 2}  # not rolled back to 1


def test_decrypt_accepts_new_session_with_nonzero_starting_seq():
    sender = KrosshairState()
    sender.seq = 49  # simulate earlier messages from this session being dropped
    sender.dk = True

    receiver = KrosshairState()
    receiver.decrypt(sender.encrypt("password"), "password")  # arrives as seq=50

    assert receiver.dk is True
    assert receiver.known_sessions == {sender.session_id: 50}


def test_decrypt_accepts_new_session_after_restart():
    receiver = KrosshairState()

    old_session = KrosshairState()
    old_session.seq = 500  # pretend this session ran for a while
    receiver.decrypt(old_session.encrypt("password"), "password")

    new_session = KrosshairState()  # simulate an app restart, with a fresh seq
    new_session.seq = 0
    new_session.dk = True
    receiver.decrypt(new_session.encrypt("password"), "password")

    assert receiver.dk is True
    assert receiver.known_sessions == {old_session.session_id: 501, new_session.session_id: 1}


def test_decrypt_accepts_upgrade_from_v0_to_v1():
    receiver = KrosshairState()

    salt = os.urandom(16)
    key = receiver.derive_key("password", salt)
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, json.dumps({"dk": True}).encode(), None)
    v0_token = base64.b64encode(salt + nonce + ciphertext).decode()

    receiver.decrypt(v0_token, "password")
    assert receiver.dk is True
    assert receiver.version == 0  # v0 carries no "version" key, so nothing to update it
    assert receiver.known_sessions == {}  # v0 never touches known_sessions at all

    sender = KrosshairState()  # a real v1 sender
    sender.dk = False
    receiver.decrypt(sender.encrypt("password"), "password")

    assert receiver.dk is False
    assert receiver.version == 1
    assert receiver.known_sessions == {sender.session_id: 1}
