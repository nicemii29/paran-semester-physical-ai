'use strict';

const { createServer } = require('./server');

const server = createServer({
  port: Number(process.env.PORT || 3000),
  host: process.env.HOST || '127.0.0.1',
  stepTimeoutMs: Number(process.env.STEP_TIMEOUT_MS || 120000),
});

server.listen();

process.on('SIGINT', async () => {
  await server.close();
  process.exit(0);
});
