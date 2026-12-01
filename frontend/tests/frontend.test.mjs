import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.resolve(__dirname, '../src');

test('Register defaults DPDP consent checkbox to false and sends consent_accepted', () => {
  const code = fs.readFileSync(path.join(srcDir, 'pages/Register.tsx'), 'utf8');
  assert.match(code, /useState\(false\)/);
  assert.doesNotMatch(code, /const \[consent, setConsent\] = useState\(true\)/);
  assert.match(code, /consent_accepted:\s*consent/);
});

test('DrunixExplorer and AdminDashboard show authentic status without hardcoded fake peers', () => {
  const explorer = fs.readFileSync(path.join(srcDir, 'pages/DrunixExplorer.tsx'), 'utf8');
  assert.doesNotMatch(explorer, /peer0\.assessor\.gigwala\.org/);
  assert.doesNotMatch(explorer, /YugabyteDB-compatible/);
  assert.match(explorer, /REAL_NETWORK/);
  assert.match(explorer, /SQLite \(Local Dev Only\)/);
  assert.match(explorer, /Local Audit-Chain Digest \(not Fabric block hash\)/);
  assert.match(explorer, /Fabric Transaction ID/);

  const admin = fs.readFileSync(path.join(srcDir, 'pages/AdminDashboard.tsx'), 'utf8');
  assert.match(admin, /SQLite \(Local Dev Only\)/);
  assert.match(admin, /YugabyteDB \(YSQL\)/);
});

test('AssessmentView uses authenticated Bearer download instead of unauthenticated anchor link', () => {
  const assView = fs.readFileSync(path.join(srcDir, 'pages/AssessmentView.tsx'), 'utf8');
  assert.match(assView, /api\.downloadReport/);
  assert.doesNotMatch(assView, /href=\{`\/api\/worker\/assessments/);
});

test('api.ts includes Authorization header in downloadReport and exposes getHealth', () => {
  const apiTs = fs.readFileSync(path.join(srcDir, 'services/api.ts'), 'utf8');
  assert.match(apiTs, /getHealth:\s*\(\)\s*=>\s*request\('\/health'\)/);
  assert.match(apiTs, /downloadReport:/);
  assert.match(apiTs, /Authorization:\s*`Bearer \$\{token\}`/);
});
