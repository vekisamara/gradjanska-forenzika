from __future__ import annotations

import unittest

from deploy.grafana_readiness import grafana_endpoints, wait_ready


def listener(address: str, *, pid: int = 123, fd: int = 9, queues: str = "0 128") -> str:
    return (
        f"LISTEN {queues} {address} 0.0.0.0:* "
        f'users:(("grafana",pid={pid},fd={fd}))\n'
    )


class GrafanaReadinessTests(unittest.TestCase):
    def test_normalizes_endpoint_and_ignores_pid_fd_and_queue_fields(self):
        first = listener("192.168.101.136:3000", pid=10, fd=5)
        second = listener("192.168.101.136:3000", pid=99, fd=31, queues="7 256")
        self.assertEqual(grafana_endpoints(first), grafana_endpoints(second))

    def test_waits_through_absent_listener_and_requires_two_health_checks(self):
        expected = {("192.168.101.136", 3000)}
        outputs = iter(("", "", listener("192.168.101.136:3000"), listener("192.168.101.136:3000")))
        health = iter((True, True))
        sleeps = []
        now = [0.0]

        def run_ss(*_args, **_kwargs):
            return next(outputs)

        wait_ready(
            next(iter(expected)),
            timeout=30,
            run_ss=run_ss,
            check_health=lambda _endpoint: next(health),
            clock=lambda: now[0],
            sleep=lambda seconds: (sleeps.append(seconds), now.__setitem__(0, now[0] + seconds)),
        )
        self.assertEqual(len(sleeps), 3)

    def test_rejects_unexpected_address_or_port(self):
        for row in (
            listener("127.0.0.1:3000"),
            listener("192.168.101.136:3001"),
        ):
            with self.subTest(row=row):
                with self.assertRaisesRegex(RuntimeError, "unexpected Grafana"):
                    wait_ready(
                        ("192.168.101.136", 3000),
                        run_ss=lambda *_args, _row=row, **_kwargs: _row,
                        check_health=lambda _endpoint: True,
                        clock=lambda: 0,
                        sleep=lambda _seconds: None,
                    )

    def test_readiness_timeout_when_endpoint_never_appears(self):
        now = [0.0]

        def sleep(seconds):
            now[0] += seconds

        with self.assertRaisesRegex(TimeoutError, "within 1s"):
            wait_ready(
                ("192.168.101.136", 3000),
                timeout=1,
                interval=0.5,
                run_ss=lambda *_args, **_kwargs: "",
                check_health=lambda _endpoint: False,
                clock=lambda: now[0],
                sleep=sleep,
            )


if __name__ == "__main__":
    unittest.main()
