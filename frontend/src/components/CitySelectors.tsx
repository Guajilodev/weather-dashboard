import { LinkOutlined } from "@ant-design/icons";
import { App, Button, Select, Space, Tooltip, Typography } from "antd";

import { foldAccents } from "../lib/format";

const { Text } = Typography;

interface Props {
  /** Cities the backend knows about. */
  cities: string[];
  selected: string[];
  slots: number;
  maxPerRequest: number;
  loading: boolean;
  onChange: (index: number, city: string | null) => void;
}

const SLOT_LABELS = ["Ciudad 1", "Ciudad 2"];

/**
 * The two city pickers (S1/S7). Searched, accent-tolerant, and mutually exclusive:
 * an option picked in one select is disabled in the other, so a comparison can
 * never collapse into a city compared with itself.
 */
export default function CitySelectors({
  cities,
  selected,
  slots,
  maxPerRequest,
  loading,
  onChange,
}: Props) {
  const { message } = App.useApp();

  const copyLink = () => {
    const url = window.location.href;
    navigator.clipboard
      .writeText(url)
      .then(() => message.success("Enlace de la comparación copiado"))
      .catch(() => message.error("No se pudo copiar; copiá la barra de direcciones"));
  };

  const options = cities.map((city) => ({ label: city, value: city }));

  return (
    <Space direction="vertical" size={10} style={{ width: "100%" }}>
      <Space size={12} align="end" wrap>
        {Array.from({ length: slots }, (_, index) => (
          <Space direction="vertical" size={2} key={SLOT_LABELS[index] ?? `slot-${index}`}>
            <Text type="secondary" style={{ fontSize: 12 }}>
              {SLOT_LABELS[index] ?? `Ciudad ${index + 1}`}
            </Text>
            <Select
              style={{ minWidth: 210 }}
              placeholder="Elegí una ciudad"
              loading={loading}
              showSearch
              allowClear
              value={selected[index] ?? undefined}
              options={options.map((option) => ({
                ...option,
                disabled: option.value !== selected[index] && selected.includes(option.value),
              }))}
              // The default filter is a plain substring match, which fails when
              // somebody types "bogota" for "Bogotá".
              filterOption={(search, option) =>
                foldAccents(String(option?.value ?? "")).includes(foldAccents(search))
              }
              onChange={(value: string | undefined) => onChange(index, value ?? null)}
            />
          </Space>
        ))}
        <Tooltip title="Copiar el enlace con las ciudades seleccionadas">
          <Button icon={<LinkOutlined />} onClick={copyLink}>
            Copiar enlace
          </Button>
        </Tooltip>
      </Space>
      <Text type="secondary" style={{ fontSize: 12 }}>
        {maxPerRequest > slots
          ? `La API acepta hasta ${maxPerRequest} ciudades por request; el dashboard compara de a dos.`
          : `La API limita cada request a ${maxPerRequest} ciudades.`}{" "}
        La selección queda en la URL, así que recargar conserva la comparación.
      </Text>
    </Space>
  );
}
