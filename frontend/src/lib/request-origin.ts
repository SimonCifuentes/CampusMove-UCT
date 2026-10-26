export function requestOriginAllowed(request: Request) {
  const origin = request.headers.get("origin");
  if (origin) {
    let parsedOrigin: URL;
    try {
      parsedOrigin = new URL(origin);
    } catch {
      return false;
    }

    const requestUrl = new URL(request.url);
    const configuredOrigin = process.env.APP_ORIGIN;
    if (configuredOrigin) {
      try {
        if (parsedOrigin.origin === new URL(configuredOrigin).origin) return true;
      } catch {
        // Ignore invalid optional configuration and continue with request headers.
      }
    }

    if (parsedOrigin.origin === requestUrl.origin) return true;

    // In container deployments, Next.js may see an internal request URL while
    // the browser uses the host address. Compare against the incoming host so
    // same-origin requests work on LAN IPs without allowing other websites.
    const forwardedHost = request.headers.get("x-forwarded-host")?.split(",")[0].trim();
    const host = forwardedHost || request.headers.get("host");
    const forwardedProtocol = request.headers.get("x-forwarded-proto")?.split(",")[0].trim();
    const protocol = forwardedProtocol ? `${forwardedProtocol.replace(/:$/, "")}:` : requestUrl.protocol;
    return Boolean(host && parsedOrigin.origin === `${protocol}//${host}`);
  }
  return request.headers.get("sec-fetch-site") !== "cross-site";
}
