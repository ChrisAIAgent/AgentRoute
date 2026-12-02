/** Decide what a collaboration poller should do after a request error. */
export function collaborationOutcome(error: unknown): 'stop' | 'keep' {
  const status = typeof error === 'object' && error !== null ? (error as {status?: unknown}).status : undefined;
  return status === 404 ? 'stop' : 'keep';
}
