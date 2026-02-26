import os
import time

import httpx

ORCHESTRATOR_URL = os.getenv('ORCHESTRATOR_URL', 'http://orchestrator-api:8080')
SCAN_INTERVAL_SECONDS = int(os.getenv('SCAN_INTERVAL_SECONDS', '300'))


def run() -> None:
    while True:
        try:
            with httpx.Client(timeout=30) as client:
                client.post(f'{ORCHESTRATOR_URL}/api/scan')
        except Exception:
            pass
        time.sleep(SCAN_INTERVAL_SECONDS)


if __name__ == '__main__':
    run()
