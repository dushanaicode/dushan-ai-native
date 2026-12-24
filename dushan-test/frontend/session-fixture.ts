export const signedInSession = {
  generation: 'editor',
  userId: '1',
  token: 'active',
};

const session = {
  capture: () => signedInSession,
  subscribe: () => () => {},
};

export function getSession() {
  return session;
}
