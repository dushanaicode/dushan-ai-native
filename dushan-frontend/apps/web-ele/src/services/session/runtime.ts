import type { AuthApi } from '../../api/core/auth';

import { getAccessTokenStorage, useAccessStore } from '@vben/stores';

import { createRandomId } from '../../utils/random-id';
import { SessionCoordinator, type SessionSnapshot } from './coordinator';
import { isSessionUserId } from './identity';

let session: SessionCoordinator;

const SHA256_K = [
  0x42_8a_2f_98, 0x71_37_44_91, 0xb5_c0_fb_cf, 0xe9_b5_db_a5, 0x39_56_c2_5b,
  0x59_f1_11_f1, 0x92_3f_82_a4, 0xab_1c_5e_d5, 0xd8_07_aa_98, 0x12_83_5b_01,
  0x24_31_85_be, 0x55_0c_7d_c3, 0x72_be_5d_74, 0x80_de_b1_fe, 0x9b_dc_06_a7,
  0xc1_9b_f1_74, 0xe4_9b_69_c1, 0xef_be_47_86, 0x0f_c1_9d_c6, 0x24_0c_a1_cc,
  0x2d_e9_2c_6f, 0x4a_74_84_aa, 0x5c_b0_a9_dc, 0x76_f9_88_da, 0x98_3e_51_52,
  0xa8_31_c6_6d, 0xb0_03_27_c8, 0xbf_59_7f_c7, 0xc6_e0_0b_f3, 0xd5_a7_91_47,
  0x06_ca_63_51, 0x14_29_29_67, 0x27_b7_0a_85, 0x2e_1b_21_38, 0x4d_2c_6d_fc,
  0x53_38_0d_13, 0x65_0a_73_54, 0x76_6a_0a_bb, 0x81_c2_c9_2e, 0x92_72_2c_85,
  0xa2_bf_e8_a1, 0xa8_1a_66_4b, 0xc2_4b_8b_70, 0xc7_6c_51_a3, 0xd1_92_e8_19,
  0xd6_99_06_24, 0xf4_0e_35_85, 0x10_6a_a0_70, 0x19_a4_c1_16, 0x1e_37_6c_08,
  0x27_48_77_4c, 0x34_b0_bc_b5, 0x39_1c_0c_b3, 0x4e_d8_aa_4a, 0x5b_9c_ca_4f,
  0x68_2e_6f_f3, 0x74_8f_82_ee, 0x78_a5_63_6f, 0x84_c8_78_14, 0x8c_c7_02_08,
  0x90_be_ff_fa, 0xa4_50_6c_eb, 0xbe_f9_a3_f7, 0xc6_71_78_f2,
];

function sha256Hex(input: string): string {
  const bytes = new TextEncoder().encode(input);
  const bitLength = bytes.length * 8;
  const paddedLength = Math.ceil((bytes.length + 9) / 64) * 64;
  const padded = new Uint8Array(paddedLength);
  padded.set(bytes);
  padded[bytes.length] = 0x80;
  const view = new DataView(padded.buffer);
  view.setUint32(
    paddedLength - 8,
    Math.floor(bitLength / 0x1_00_00_00_00),
    false,
  );
  view.setUint32(paddedLength - 4, bitLength >>> 0, false);

  let h0 = 0x6a_09_e6_67;
  let h1 = 0xbb_67_ae_85;
  let h2 = 0x3c_6e_f3_72;
  let h3 = 0xa5_4f_f5_3a;
  let h4 = 0x51_0e_52_7f;
  let h5 = 0x9b_05_68_8c;
  let h6 = 0x1f_83_d9_ab;
  let h7 = 0x5b_e0_cd_19;

  const w = new Uint32Array(64);
  for (let offset = 0; offset < paddedLength; offset += 64) {
    for (let i = 0; i < 16; i++) {
      w[i] = view.getUint32(offset + i * 4, false);
    }
    for (let i = 16; i < 64; i++) {
      const s0 =
        ((w[i - 15]! >>> 7) | (w[i - 15]! << 25)) ^
        ((w[i - 15]! >>> 18) | (w[i - 15]! << 14)) ^
        (w[i - 15]! >>> 3);
      const s1 =
        ((w[i - 2]! >>> 17) | (w[i - 2]! << 15)) ^
        ((w[i - 2]! >>> 19) | (w[i - 2]! << 13)) ^
        (w[i - 2]! >>> 10);
      w[i] = (w[i - 16]! + s0 + w[i - 7]! + s1) >>> 0;
    }
    let a = h0;
    let b = h1;
    let c = h2;
    let d = h3;
    let e = h4;
    let f = h5;
    let g = h6;
    let h = h7;
    for (let i = 0; i < 64; i++) {
      const s1 =
        ((e >>> 6) | (e << 26)) ^
        ((e >>> 11) | (e << 21)) ^
        ((e >>> 25) | (e << 7));
      const ch = (e & f) ^ (~e & g);
      const temp1 = (h + s1 + ch + SHA256_K[i]! + w[i]!) >>> 0;
      const s0 =
        ((a >>> 2) | (a << 30)) ^
        ((a >>> 13) | (a << 19)) ^
        ((a >>> 22) | (a << 10));
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (s0 + maj) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d + temp1) >>> 0;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) >>> 0;
    }
    h0 = (h0 + a) >>> 0;
    h1 = (h1 + b) >>> 0;
    h2 = (h2 + c) >>> 0;
    h3 = (h3 + d) >>> 0;
    h4 = (h4 + e) >>> 0;
    h5 = (h5 + f) >>> 0;
    h6 = (h6 + g) >>> 0;
    h7 = (h7 + h) >>> 0;
  }

  return [h0, h1, h2, h3, h4, h5, h6, h7]
    .map((word) => word.toString(16).padStart(8, '0'))
    .join('');
}

function sessionPairingTag({ generation, token, userId }: SessionSnapshot) {
  return sha256Hex([generation, userId, token].join('\0'));
}

function formatSessionMarker(snapshot: SessionSnapshot) {
  const { generation, userId } = snapshot;
  return [
    generation,
    createRandomId(),
    userId === null ? '' : userId,
    sessionPairingTag(snapshot),
  ].join(':');
}

function parseSessionMarker(marker: string) {
  const parts = marker.split(':');
  if (parts.length !== 4) return null;
  const [generation, nonce, id, tag] = parts;
  if (!generation || !nonce || !tag) return null;
  const userId = id === '' ? null : id;
  if (userId !== null && !isSessionUserId(userId)) return null;
  return { generation, tag, userId };
}

function pairedSession(
  parsed: NonNullable<ReturnType<typeof parseSessionMarker>>,
  token: null | string,
): null | SessionSnapshot {
  if ((token === null) !== (parsed.userId === null) || token === '')
    return null;
  const snapshot = {
    generation: parsed.generation,
    token,
    userId: parsed.userId,
  };
  return sessionPairingTag(snapshot) === parsed.tag ? snapshot : null;
}

type StoredSessionState =
  | { marker: null; status: 'empty' }
  | { marker: null; status: 'missing' }
  | { marker: string; snapshot: SessionSnapshot; status: 'valid' }
  | { marker: string; status: 'invalid' }
  | { marker: string; status: 'unpaired' };

export function setupSession(options: {
  expire: () => Promise<void>;
  namespace: string;
  refresh: (
    signal: AbortSignal,
    accessToken: string,
  ) => Promise<AuthApi.LoginResult>;
}) {
  const access = useAccessStore();
  const tokens = getAccessTokenStorage(options.namespace);
  const key = `${options.namespace}:session`;
  let hydratedMarker: null | string | undefined;

  function clearAccessState() {
    access.setAccessToken(null);
    access.setRefreshToken(null);
    access.setAccessCodes([]);
    access.unlockScreen();
  }

  function inspectStoredSession(forceHydrate: boolean): StoredSessionState {
    const marker = localStorage.getItem(key);
    if (marker === null) {
      const token =
        forceHydrate || hydratedMarker !== null
          ? tokens.read()
          : access.accessToken;
      hydratedMarker = null;
      access.setAccessToken(null);
      return { marker: null, status: token === null ? 'empty' : 'missing' };
    }

    const parsed = parseSessionMarker(marker);
    if (parsed === null) {
      hydratedMarker = null;
      access.setAccessToken(null);
      return { marker, status: 'invalid' };
    }

    // 未配对的令牌不能短暂进入 Pinia，订阅者可能同步观察到它。
    const hydrate = forceHydrate || marker !== hydratedMarker;
    const token = hydrate ? tokens.read() : access.accessToken;
    const snapshot = pairedSession(parsed, token);
    if (snapshot !== null) {
      if (hydrate) {
        hydratedMarker = marker;
        access.setAccessToken(token);
      }
      return { marker, snapshot, status: 'valid' };
    }

    // 检测到代次标记与持久令牌失配时重读一次，仍失配则拒收半提交快照，避免错配身份。
    const latestMarker = localStorage.getItem(key);
    if (latestMarker !== null) {
      const latestParsed = parseSessionMarker(latestMarker);
      if (latestParsed !== null) {
        const latest = pairedSession(latestParsed, tokens.read());
        if (latest !== null) {
          hydratedMarker = latestMarker;
          access.setAccessToken(latest.token);
          return { marker: latestMarker, snapshot: latest, status: 'valid' };
        }
      }
    }

    hydratedMarker = null;
    access.setAccessToken(null);
    return { marker, status: 'unpaired' };
  }

  function readSnapshot(): SessionSnapshot {
    const state = inspectStoredSession(false);
    if (state.status === 'valid') return state.snapshot;
    if (state.status === 'empty')
      return { generation: 'cleared', token: null, userId: null };
    if (state.status === 'missing') {
      return { generation: 'missing', token: null, userId: null };
    }
    if (state.status === 'invalid') {
      return {
        generation: `invalid:${state.marker}`,
        token: null,
        userId: null,
      };
    }
    return {
      generation: `unpaired:${state.marker}`,
      token: null,
      userId: null,
    };
  }

  function clearPersistedSession() {
    clearAccessState();
    tokens.write(null);
    localStorage.removeItem(key);
    hydratedMarker = null;
  }

  const startupState = inspectStoredSession(true);
  let startupSnapshot: SessionSnapshot;
  if (startupState.status === 'valid') {
    startupSnapshot = startupState.snapshot;
  } else if (startupState.status === 'empty') {
    startupSnapshot = {
      generation: createRandomId(),
      token: null,
      userId: null,
    };
  } else {
    clearAccessState();
    startupSnapshot = { generation: 'cleared', token: null, userId: null };
  }

  let initialReadPending = true;
  session = new SessionCoordinator({
    commitLock(operation) {
      if (
        typeof navigator !== 'undefined' &&
        navigator.locks !== undefined &&
        navigator.locks !== null
      ) {
        return navigator.locks.request(`${key}:commit`, async () =>
          operation(),
        );
      }
      return operation();
    },
    expire: options.expire,
    async lock(operation) {
      if (
        typeof navigator === 'undefined' ||
        navigator.locks === undefined ||
        navigator.locks === null
      )
        throw new Error('会话凭据变更需要支持 Web Locks 的安全浏览环境');
      return navigator.locks.request('dushan:auth:cookie', operation);
    },
    read() {
      if (initialReadPending) {
        initialReadPending = false;
        return startupSnapshot;
      }
      return readSnapshot();
    },
    refresh: options.refresh,
    subscribe(listener) {
      const onStorage = (event: StorageEvent) => {
        if (
          event.storageArea === localStorage &&
          (event.key === key || event.key === null)
        )
          listener();
      };
      window.addEventListener('storage', onStorage);
      return () => window.removeEventListener('storage', onStorage);
    },
    write(snapshot) {
      tokens.write(snapshot.token);
      // 标记将用户编号与代次、令牌摘要配对，不能单独替换主体。
      const marker = formatSessionMarker(snapshot);
      localStorage.setItem(key, marker);
      hydratedMarker = marker;
      if (snapshot.token === null) {
        clearAccessState();
      } else {
        access.setAccessToken(snapshot.token);
      }
    },
  });

  if (startupState.status === 'empty') {
    session.reconcileInitial(() => {
      const current = inspectStoredSession(true);
      if (current.status === 'empty') {
        const marker = formatSessionMarker(startupSnapshot);
        localStorage.setItem(key, marker);
        hydratedMarker = marker;
        return { snapshot: startupSnapshot, source: 'silent' };
      }
      if (current.status === 'valid') {
        return { snapshot: current.snapshot, source: 'external' };
      }
      clearPersistedSession();
      return {
        snapshot: { generation: 'cleared', token: null, userId: null },
        source: 'silent',
      };
    });
  } else if (startupState.status !== 'valid') {
    session.reconcileInitial(() => {
      const current = inspectStoredSession(true);
      if (current.status === 'valid') {
        return { snapshot: current.snapshot, source: 'external' };
      }
      if (current.status !== 'empty') {
        clearPersistedSession();
      } else {
        hydratedMarker = null;
      }
      return {
        snapshot: { generation: 'cleared', token: null, userId: null },
        source: 'silent',
      };
    });
  }

  session.install();
  return session;
}

export function getSession() {
  return session;
}
