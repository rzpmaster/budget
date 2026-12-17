import imaplib
import ssl
from unittest.mock import Mock, call

import pytest

from app.consumption import mailbox_jobs as jobs


@pytest.fixture
def addresses(monkeypatch):
    ips = ["192.0.2.1", "192.0.2.1", "192.0.2.2"]
    results = [(0, 0, 0, "", (ip, 993)) for ip in ips]
    monkeypatch.setattr(jobs.socket, "getaddrinfo", Mock(return_value=results))


def test_tls_timeout_uses_next_address_with_original_hostname(addresses, monkeypatch):
    raw = [Mock(), Mock()]
    dial = Mock(side_effect=raw)
    monkeypatch.setattr(jobs.socket, "create_connection", dial)
    context = Mock()
    context.wrap_socket.side_effect = [TimeoutError(), Mock()]
    monkeypatch.setattr(jobs.ssl, "create_default_context", lambda: context)
    monkeypatch.setattr(jobs._QQClient, "_connect", lambda self: None)
    login = Mock()
    monkeypatch.setattr(jobs._QQClient, "login", login)
    monkeypatch.setattr(jobs._QQClient, "select", Mock(return_value=("OK", [])))
    client = jobs.open_mailbox("test@example.test", "test-code")
    assert [c.args[0] for c in dial.call_args_list] == [("192.0.2.1", 993), ("192.0.2.2", 993)]
    assert context.wrap_socket.call_args_list == [
        call(sock, server_hostname="imap.qq.com") for sock in raw
    ]
    raw[0].close.assert_called_once()
    login.assert_called_once()
    client.shutdown()


def test_login_rejection_is_not_retried(addresses, monkeypatch):
    client = Mock()
    client.login.side_effect = imaplib.IMAP4.error("rejected")
    connect = Mock(return_value=client)
    monkeypatch.setattr(jobs, "_QQClient", connect)
    assert jobs.test_connection("test@example.test", "test-code") == "authentication_failed"
    connect.assert_called_once()
    client.shutdown.assert_called_once()


@pytest.mark.parametrize("error, attempts", [(ssl.SSLCertVerificationError(), 1), (TimeoutError(), 3)])
def test_connection_attempts_are_bounded(addresses, monkeypatch, error, attempts):
    connect = Mock(side_effect=error)
    monkeypatch.setattr(jobs, "_QQClient", connect)
    with pytest.raises(type(error)):
        jobs.open_mailbox("test@example.test", "test-code")
    assert connect.call_count == attempts


def test_interrupted_read_discards_partial_batch_and_reconnects():
    first, second = Mock(), Mock()
    for client in (first, second):
        client.response.return_value = ("UIDVALIDITY", [b"77"])
    first.uid.side_effect = [("OK", [b"1 2 3"]), ("OK", [b"2 (RFC822.SIZE 6000000)"]), TimeoutError()]
    second.uid.side_effect = [("OK", [b"1 2 3"]), ("OK", [b"2 (RFC822.SIZE 6000000)"]),
                              ("OK", [b"3 (RFC822.SIZE 6000000)"])]
    batch = jobs.fetch_messages(Mock(side_effect=[first, second]), "test@example.test", "code",
                                ["sender@example.test"], None, [("77", "1")])
    assert batch == ("77", [("2", "", "oversize"), ("3", "", "oversize")])
    first.shutdown.assert_called_once()
    second.logout.assert_called_once()
