/** Full page loads, in one place so tests can stand in for them (jsdom cannot navigate). */
export const browser = {
  assign: (url: string) => window.location.assign(url),
  replace: (url: string) => window.location.replace(url),
};
