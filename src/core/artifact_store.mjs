import fs from 'node:fs/promises';
import path from 'node:path';
import crypto from 'node:crypto';

const idPattern = /^[0-9a-f]{64}$/;
const sha256 = bytes => crypto.createHash('sha256').update(bytes).digest('hex');

export class ArtifactStore {
  constructor(stateDir) {
    this.stateDir = stateDir;
  }

  async directory(create) {
    const root = await fs.realpath(this.stateDir);
    const directory = path.join(root, 'artifacts');
    if (create) await fs.mkdir(directory, { recursive: true });
    if (await fs.realpath(directory) !== directory) throw Error('Artifact directory resolves outside its runtime location');
    return directory;
  }

  async save(json) {
    const bytes = Buffer.from(json, 'utf8');
    const id = sha256(bytes);
    const directory = await this.directory(true);
    const target = path.join(directory, id + '.json');
    const temporary = path.join(directory, id + '.' + crypto.randomUUID() + '.tmp');
    try {
      await fs.writeFile(temporary, bytes, { flag: 'wx' });
      await fs.rename(temporary, target);
    } finally {
      await fs.unlink(temporary).catch(error => { if (error.code !== 'ENOENT') throw error; });
    }
    return { uri: 'arcgis://artifacts/' + id, sha256: id, bytes: bytes.length };
  }

  async read(id) {
    if (typeof id !== 'string' || !idPattern.test(id)) throw Error('Invalid artifact ID');
    const filename = path.join(await this.directory(false), id + '.json');
    const file = await fs.lstat(filename).catch(error => {
      if (error.code === 'ENOENT') throw Error('Unknown artifact ID');
      throw error;
    });
    if (!file.isFile() || file.nlink !== 1) throw Error('Invalid artifact backing file');
    const bytes = await fs.readFile(filename);
    if (sha256(bytes) !== id) throw Error('Artifact SHA-256 mismatch');
    return bytes.toString('utf8');
  }
}
