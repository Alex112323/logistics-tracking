import http from 'k6/http';
import {check, fail, sleep} from 'k6';
import {Trend} from 'k6/metrics';
import {options as defaults, recordBackend} from './load.js';

const url = 'http://haproxy:8080';
const reads = new Trend('authorized_reads', true);
export const options = {
  ...defaults,
  thresholds: {...defaults.thresholds, authorized_reads: ['p(95)<500']},
};

function headers(token) {
  const result = {'Content-Type': 'application/json'};
  if (token) result.Authorization = 'Bearer ' + token;
  return {headers: result};
}

function post(path, body, expected, token) {
  const response = http.post(url + path, JSON.stringify(body), headers(token));
  if (response.status !== expected) fail(path + ' returned ' + response.status);
}

function login(username, password) {
  const response = http.post(url + '/auth/token', {username, password});
  if (response.status !== 200) fail('login failed ' + response.status);
  return response.json('access_token');
}

export function setup() {
  const id = 'K6-' + Date.now();
  const client = 'client-' + id;
  const courier = 'courier-' + id;
  const password = id + '-' + Math.random().toString(36);
  const admin = login(__ENV.ADMIN_USERNAME, __ENV.ADMIN_PASSWORD);
  post('/auth/register', {username: client, password, role: 'client'}, 201);
  post('/auth/register', {username: courier, password, role: 'courier'}, 201);
  post('/admin/approve/' + courier, {}, 200, admin);
  const writer = login(courier, password);
  const reader = login(client, password);
  const path = '/shipments/' + id;
  post(path, {client_id: client, status: 'created'}, 202, writer);
  return {path, reader, writer, client};
}

export default function (data) {
  const res = http.get(url + data.path, headers(data.reader));
  reads.add(res.timings.duration);
  recordBackend(res);
  check(res, {
    'authorized cache hit': r => r.status === 200 && r.json('source') === 'cache'
      && r.json('client_id') === data.client && r.json('status') === 'created',
  });
  sleep(0.05);
}

export function teardown(data) {
  const res = http.del(url + data.path, null, headers(data.writer));
  if (res.status !== 202) fail('cleanup failed ' + res.status);
}
