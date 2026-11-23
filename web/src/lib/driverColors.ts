const PALETTE_SIZE = 24;

export function driverColorClass(index: number) {
  return `driver-${index % PALETTE_SIZE + 1}`;
}

export function driverColor(index: number, tokens: CSSStyleDeclaration) {
  return tokens.getPropertyValue(`--d${index % PALETTE_SIZE + 1}`).trim()
    || tokens.getPropertyValue('--c-primary').trim();
}
