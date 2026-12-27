"""Exercise the installed gcloud CLI against loopback without Google credentials."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading

CLI = Path(__file__).resolve().parents[1] / 'bin' / 'ipv4-run'


class IPv6Server(HTTPServer):
    address_family = socket.AF_INET6


class ProjectHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.received = True
        path = self.path.split('?')[0]
        if 'Authorization' in self.headers or not path.endswith('/projects/ipv4-run-test'):
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(b'{"projectId":"ipv4-run-test"}')


def main():
    query = ['gcloud', 'projects', 'describe', 'ipv4-run-test', '--format=value(projectId)', '--quiet']
    with (
        tempfile.TemporaryDirectory() as config,
        HTTPServer(('127.0.0.1', 0), ProjectHandler) as v4,
        IPv6Server(('::1', 0), ProjectHandler) as v6,
    ):
        env = dict(
            os.environ, CLOUDSDK_CONFIG=config, CLOUDSDK_AUTH_DISABLE_CREDENTIALS='true',
            CLOUDSDK_CORE_DISABLE_USAGE_REPORTING='true',
            CLOUDSDK_COMPONENT_MANAGER_DISABLE_UPDATE_CHECK='true',
            NO_PROXY='localhost,127.0.0.1,::1,[::1]', no_proxy='localhost,127.0.0.1,::1,[::1]',
        )
        subprocess.run([CLI, 'gcloud', 'version'], env=env, check=True, timeout=30)
        for server in (v4, v6):
            server.received = False
            threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            endpoint = 'CLOUDSDK_API_ENDPOINT_OVERRIDES_CLOUDRESOURCEMANAGER'
            env[endpoint] = f'http://localhost:{v4.server_port}/'
            output = subprocess.check_output([CLI, *query], env=env, text=True, timeout=30)
            if not v4.received or output.strip() != 'ipv4-run-test':
                raise RuntimeError('gcloud did not read the local IPv4 response')

            # Prove that gcloud itself can reach IPv6 before checking the wrapper.
            env[endpoint] = f'http://[::1]:{v6.server_port}/'
            subprocess.run(query, env=env, check=True, timeout=30)
            if not v6.received:
                raise RuntimeError('unwrapped gcloud did not reach the IPv6 server')
            v6.received = False
            blocked = subprocess.run([CLI, *query], env=env, capture_output=True, timeout=120)
            if blocked.returncode <= 0 or b'ipv4-run: ' in blocked.stderr or v6.received:
                raise RuntimeError('expected gcloud to fail without reaching IPv6')
        finally:
            v4.shutdown()
            v6.shutdown()
        print('ipv4-run gcloud reached IPv4 and rejected IPv6')


if __name__ == '__main__':
    main()
