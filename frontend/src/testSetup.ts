import "@testing-library/jest-dom";

// Polyfill ResizeObserver for Recharts / D3 responsive containers in jsdom tests.
class ResizeObserverMock {
  observe() {}
  unobserve() {}
  disconnect() {}
}

if (typeof window !== "undefined" && !window.ResizeObserver) {
  window.ResizeObserver = ResizeObserverMock;
}
