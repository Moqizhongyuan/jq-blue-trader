export async function call(action, payload = {}) {
  const request = { ...payload, action }
  const result = window.blueTrader
    ? await window.blueTrader.request(request)
    : await window.webkit.messageHandlers.trader.postMessage(request)
  if (result.error) throw new Error(result.error)
  return result
}

export function position(rect, frame, x, y) {
  const u = (x - rect.left) / rect.width
  const v = (y - rect.top) / rect.height
  if (!(u >= 0 && v >= 0 && u < 1 && v < 1)) return null
  return [Math.floor(u * frame.width), Math.floor(v * frame.height)]
}
