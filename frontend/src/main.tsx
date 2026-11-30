import React from "react";
import ReactDOM from "react-dom/client";
import { App as AntApp, ConfigProvider, theme } from "antd";
import esES from "antd/locale/es_ES";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import dayjs from "dayjs";
import "dayjs/locale/es";

import App from "./App";
import { useTheme } from "./hooks/useTheme";
import "./styles.css";

dayjs.locale("es");

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
      staleTime: 15_000,
    },
  },
});

function Root() {
  const { isDark, toggle } = useTheme();

  return (
    <ConfigProvider
      locale={esES}
      theme={{
        algorithm: isDark ? theme.darkAlgorithm : theme.defaultAlgorithm,
        token: isDark
          ? {
              colorPrimary: "#4c8dff",
              colorBgBase: "#0b1120",
              colorBgContainer: "#111827",
              colorBgElevated: "#182234",
              colorBorder: "#24324a",
              colorBorderSecondary: "#1c273b",
              borderRadius: 12,
            }
          : {
              colorPrimary: "#2f6fed",
              colorBgContainer: "#ffffff",
              borderRadius: 12,
            },
      }}
    >
      <QueryClientProvider client={queryClient}>
        <AntApp>
          <App isDark={isDark} onToggleTheme={toggle} />
        </AntApp>
      </QueryClientProvider>
    </ConfigProvider>
  );
}

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>,
);
