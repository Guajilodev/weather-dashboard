import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { App as AntApp, ConfigProvider } from "antd";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import FloatingChat from "../src/components/FloatingChat";
import { CONVERSATIONS_KEY } from "../src/hooks/useConversations";

function renderFloating(props: {
  open: boolean;
  selectedCities?: string[];
  expanded?: boolean;
}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  client.setQueryData(CONVERSATIONS_KEY, { count: 0, results: [] });

  return renderToStaticMarkup(
    h(
      ConfigProvider,
      null,
      h(
        AntApp,
        null,
        h(
          QueryClientProvider,
          { client },
          h(FloatingChat, {
            open: props.open,
            onToggle: () => {},
            onClose: () => {},
            selectedCities: props.selectedCities ?? ["Buenos Aires", "Madrid"],
            pendingPrompt: null,
            onPendingPromptHandled: () => {},
            defaultExpanded: props.expanded ?? false,
          }),
        ),
      ),
    ),
  );
}

describe("FloatingChat", () => {
  it("renders the floating launcher button without mounting ChatPanel while closed", () => {
    const markup = renderFloating({ open: false });

    expect(markup).toContain("floating-chat-fab");
    expect(markup).toContain("Asistente del clima");
    expect(markup).not.toContain("ant-modal-mask");
    expect(markup).not.toContain("ant-drawer-mask");
    expect(markup).not.toContain("floating-chat-window-open");
    expect(markup).not.toContain("chat-layout-embedded");
  });

  it("renders the non-blocking floating window with active city context when open", () => {
    const markup = renderFloating({
      open: true,
      selectedCities: ["Buenos Aires", "Madrid"],
    });

    expect(markup).toContain("floating-chat-window");
    expect(markup).toContain("floating-chat-window-open");
    expect(markup).toContain("Buenos Aires · Madrid");
    expect(markup).toContain("Ampliar");
    expect(markup).not.toContain("ant-modal-mask");
    expect(markup).not.toContain("ant-drawer-mask");
  });
});
