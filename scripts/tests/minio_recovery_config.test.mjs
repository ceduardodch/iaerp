import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const root = new URL('../../', import.meta.url);
const compose = readFileSync(new URL('compose.coolify.yaml', root), 'utf8');
const minio = compose.match(/^  minio:\n((?:    .*\n|\n)+)/m)?.[1];

// Recovery must use the exact cached official manifest. Changing only its
// reference/pull policy must not change the storage mount or runtime settings.
test('production MinIO uses the verified manifest without a registry pull', () => {
  assert.ok(minio, 'MinIO service must exist');
  assert.match(minio, /^    image: quay\.io\/minio\/minio@sha256:14cea493d9a34af32f524e538b8346cf79f3321eff8e708c1e2960462bd8936e$/m);
  assert.match(minio, /^    pull_policy: never$/m);
  assert.doesNotMatch(minio, /^    build:/m);
});

test('recovery preserves every other MinIO runtime and storage setting', () => {
  const unchanged = minio.replace(/^    (?:image|pull_policy):[^\n]*\n/gm, '').trimEnd();
  assert.equal(unchanged, `    restart: unless-stopped
    command: server /data
    environment:
      MINIO_ROOT_USER: \${MINIO_ACCESS_KEY}
      MINIO_ROOT_PASSWORD: \${MINIO_SECRET_KEY}
      MINIO_SERVER_URL: https://iaerp-files.b2b.com.ec
    volumes:
      - iaerp-minio-data:/data
    ports:
      - "127.0.0.1:18219:9000"
    networks:
      default:
        aliases:
          - iaerp-staging-minio
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:9000/minio/health/live"]
      interval: 10s
      timeout: 5s
      retries: 30`);
  assert.match(compose, /^  iaerp-minio-data:\s*$/m);
});

test('the production deployment config job runs this check before deployment', () => {
  const workflow = readFileSync(new URL('.github/workflows/ci.yml', root), 'utf8');
  const job = workflow.match(/^  deployment-config:\n([\s\S]*?)(?=^  [\w-]+:|$(?![\s\S]))/m)?.[1];
  assert.ok(job);
  assert.match(job, /node --test scripts\/tests\/minio_recovery_config\.test\.mjs/);
  assert.match(workflow, /needs\.deployment-config\.result == 'success'/);
});
