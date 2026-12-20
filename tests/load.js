import http from 'k6/http';
import {check, sleep} from 'k6';
import {Counter} from 'k6/metrics';

const api1 = new Counter('api1_requests');
const api2 = new Counter('api2_requests');
export const options = {
  vus: 12, duration: '30s',
  thresholds: {
    http_req_failed: ['rate<0.01'],
    http_req_duration: ['p(95)<500'],
    checks: ['rate==1'],
    api1_requests: ['count>0'], api2_requests: ['count>0'],
  },
};

export function recordBackend(response) {
  const server = response.headers['X-Backend'];
  api1.add(server === 'api1' ? 1 : 0);
  api2.add(server === 'api2' ? 1 : 0);
  check(response, {
    'known backend': () => ['api1','api2'].includes(server),
  });
}

export default function () {
  const response = http.get('http://haproxy:8080/');
  recordBackend(response);
  check(response, {
    'hello world': r => r.status === 200 && r.json('message') === 'Hello, world!',
  });
  sleep(0.05);
}
