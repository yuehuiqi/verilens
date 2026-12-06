// 零依赖二维码编码器：字节模式、纠错等级 M、版本 1-10（最长约 210 字节，足够放链接）。
// 返回布尔矩阵，true 为黑。算法按 ISO/IEC 18004。
const ECC = [0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26];      // 每块纠错码字数（M）
const BLK = [0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5];                // 块数（M）
const RAW = [0, 26, 44, 70, 100, 134, 172, 196, 242, 292, 346]; // 总码字数
const ALIGN = [[], [], [6, 18], [6, 22], [6, 26], [6, 30], [6, 34], [6, 22, 38], [6, 24, 42], [6, 26, 46], [6, 28, 50]];

const gmul = (x, y) => { let z = 0; for (let i = 7; i >= 0; i--) { z = (z << 1) ^ ((z >>> 7) * 0x11d); z ^= ((y >>> i) & 1) * x; } return z & 255; };
function rsDivisor(n) {
  const r = new Array(n).fill(0); r[n - 1] = 1; let root = 1;
  for (let i = 0; i < n; i++) { for (let j = 0; j < n; j++) { r[j] = gmul(r[j], root); if (j + 1 < n) r[j] ^= r[j + 1]; } root = gmul(root, 2); }
  return r;
}
function rsRemainder(data, div) {
  const r = new Array(div.length).fill(0);
  for (const b of data) { const f = b ^ r.shift(); r.push(0); div.forEach((c, i) => (r[i] ^= gmul(c, f))); }
  return r;
}

export function qrMatrix(text) {
  const bytes = [...new TextEncoder().encode(text)];
  let ver = 1;
  for (; ver <= 10; ver++) if (4 + (ver < 10 ? 8 : 16) + bytes.length * 8 <= (RAW[ver] - ECC[ver] * BLK[ver]) * 8) break;
  if (ver > 10) return null;
  const cap = RAW[ver] - ECC[ver] * BLK[ver], bits = [];
  const put = (v, n) => { for (let i = n - 1; i >= 0; i--) bits.push((v >>> i) & 1); };
  put(4, 4); put(bytes.length, ver < 10 ? 8 : 16); bytes.forEach((b) => put(b, 8));
  put(0, Math.min(4, cap * 8 - bits.length)); while (bits.length % 8) bits.push(0);
  const data = []; for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  for (let p = 0xec; data.length < cap; p ^= 0xec ^ 0x11) data.push(p);
  // 分块、纠错、交织
  const nb = BLK[ver], ne = ECC[ver], short = nb - (RAW[ver] % nb), slen = Math.floor(RAW[ver] / nb) - ne, div = rsDivisor(ne), blocks = [];
  for (let i = 0, k = 0; i < nb; i++) { const d = data.slice(k, k + slen + (i < short ? 0 : 1)); k += d.length; blocks.push({ d, e: rsRemainder(d, div) }); }
  const out = [];
  for (let i = 0; i <= slen; i++) blocks.forEach((b) => i < b.d.length && out.push(b.d[i]));
  for (let i = 0; i < ne; i++) blocks.forEach((b) => out.push(b.e[i]));

  const N = ver * 4 + 17, M = Array.from({ length: N }, () => new Array(N).fill(false)), F = M.map((r) => r.slice());
  const set = (x, y, v) => { M[y][x] = !!v; F[y][x] = true; };
  for (let i = 0; i < N; i++) { set(6, i, i % 2 === 0); set(i, 6, i % 2 === 0); }
  [[3, 3], [N - 4, 3], [3, N - 4]].forEach(([cx, cy]) => {
    for (let dy = -4; dy <= 4; dy++) for (let dx = -4; dx <= 4; dx++) {
      const d = Math.max(Math.abs(dx), Math.abs(dy)), x = cx + dx, y = cy + dy;
      if (x >= 0 && x < N && y >= 0 && y < N) set(x, y, d !== 2 && d !== 4);
    }
  });
  const al = ALIGN[ver], last = al.length - 1;
  al.forEach((cx, i) => al.forEach((cy, j) => {
    if ((i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)) return;
    for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) set(cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
  }));
  const format = (mask) => {
    const d = (0 << 3) | mask; let r = d; // 等级 M 的标识为 00
    for (let i = 0; i < 10; i++) r = (r << 1) ^ ((r >>> 9) * 0x537);
    const b = ((d << 10) | r) ^ 0x5412, g = (i) => (b >>> i) & 1;
    for (let i = 0; i <= 5; i++) set(8, i, g(i));
    set(8, 7, g(6)); set(8, 8, g(7)); set(7, 8, g(8));
    for (let i = 9; i < 15; i++) set(14 - i, 8, g(i));
    for (let i = 0; i < 8; i++) set(N - 1 - i, 8, g(i));
    for (let i = 8; i < 15; i++) set(8, N - 15 + i, g(i));
    set(8, N - 8, 1);
  };
  format(0);
  if (ver >= 7) {
    let r = ver; for (let i = 0; i < 12; i++) r = (r << 1) ^ ((r >>> 11) * 0x1f25);
    const b = (ver << 12) | r;
    for (let i = 0; i < 18; i++) { const a = N - 11 + (i % 3), c = Math.floor(i / 3), v = (b >>> i) & 1; set(a, c, v); set(c, a, v); }
  }
  let k = 0;
  for (let right = N - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let v = 0; v < N; v++) for (let j = 0; j < 2; j++) {
      const x = right - j, y = ((right + 1) & 2) === 0 ? N - 1 - v : v;
      if (!F[y][x] && k < out.length * 8) { M[y][x] = !!((out[k >>> 3] >>> (7 - (k & 7))) & 1); k++; }
    }
  }
  const MASK = [(x, y) => (x + y) % 2, (x, y) => y % 2, (x) => x % 3, (x, y) => (x + y) % 3, (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2,
    (x, y) => ((x * y) % 2) + ((x * y) % 3), (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2, (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2];
  const apply = (m) => { for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) if (!F[y][x] && MASK[m](x, y) === 0) M[y][x] = !M[y][x]; };
  const penalty = () => {
    let p = 0, dark = 0;
    const line = (get) => { for (let a = 0; a < N; a++) { let run = 1; for (let b = 1; b <= N; b++) { if (b < N && get(a, b) === get(a, b - 1)) run++; else { if (run >= 5) p += run - 2; run = 1; } } } };
    line((a, b) => M[a][b]); line((a, b) => M[b][a]);
    for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
      if (M[y][x]) dark++;
      if (x + 1 < N && y + 1 < N && M[y][x] === M[y][x + 1] && M[y][x] === M[y + 1][x] && M[y][x] === M[y + 1][x + 1]) p += 3;
    }
    return p + Math.floor(Math.abs(dark * 20 - N * N * 10) / (N * N)) * 10;
  };
  let best = 0, bp = Infinity;
  for (let m = 0; m < 8; m++) { apply(m); format(m); const p = penalty(); if (p < bp) { bp = p; best = m; } apply(m); }
  apply(best); format(best);
  return M;
}
