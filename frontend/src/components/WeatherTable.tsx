import { useMemo, useState } from "react";
import { DownloadOutlined, ReloadOutlined } from "@ant-design/icons";
import { Alert, Button, DatePicker, Select, Space, Table, Typography } from "antd";
import type { TableProps } from "antd";
import type { Dayjs } from "dayjs";

import { useWeatherHistory } from "../hooks/useWeatherHistory";
import type { HistoryFilters } from "../lib/queryKeys";
import { DATE_PARAM_FORMAT, formatCondition, formatDateTime, formatMetric } from "../lib/format";
import { errorMessage } from "../lib/errors";
import type { WeatherRecord } from "../lib/types";

const { Text } = Typography;

interface Props {
  cities: string[];
}

const PAGE_SIZE_OPTIONS = [10, 20, 50, 100];
const DEFAULT_PAGE_SIZE = 10;

export default function WeatherTable({ cities }: Props) {
  const [city, setCity] = useState<string | null>(null);
  const [range, setRange] = useState<[Dayjs | null, Dayjs | null] | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE);

  const filters = useMemo<HistoryFilters>(() => {
    const from = range?.[0]?.format(DATE_PARAM_FORMAT) ?? null;
    const to = range?.[1]?.format(DATE_PARAM_FORMAT) ?? null;
    return { city, from, to, page, pageSize };
  }, [city, range, page, pageSize]);

  const history = useWeatherHistory(filters);

  const exportUrl = useMemo(() => {
    const params = new URLSearchParams();
    if (filters.city) {
      params.set("city", filters.city);
    }
    if (filters.from) {
      params.set("from", filters.from);
    }
    if (filters.to) {
      params.set("to", filters.to);
    }
    const query = params.toString();
    return `/api/weather/export/${query ? `?${query}` : ""}`;
  }, [filters]);

  const resetPage = () => setPage(1);

  const columns = useMemo<TableProps<WeatherRecord>["columns"]>(
    () => [
      { title: "Ciudad", dataIndex: "city", width: 130 },
      {
        title: "Condición",
        dataIndex: "condition",
        width: 170,
        render: (value: string) => <Text style={{ fontSize: 12 }}>{formatCondition(value)}</Text>,
      },
      {
        title: "Temperatura",
        dataIndex: "temperature",
        width: 110,
        align: "right",
        render: (value: number) => formatMetric(value, "temperature"),
      },
      {
        title: "Sensación",
        dataIndex: "feels_like",
        width: 110,
        align: "right",
        render: (value: number | null) => formatMetric(value, "feels_like"),
      },
      {
        title: "Humedad",
        dataIndex: "humidity",
        width: 100,
        align: "right",
        render: (value: number) => formatMetric(value, "humidity"),
      },
      {
        title: "Viento",
        dataIndex: "wind_speed",
        width: 100,
        align: "right",
        render: (value: number) => formatMetric(value, "wind_speed"),
      },
      {
        title: "Presión",
        dataIndex: "pressure",
        width: 105,
        align: "right",
        render: (value: number | null) => formatMetric(value, "pressure"),
      },
      {
        title: "Fecha y hora",
        dataIndex: "timestamp",
        width: 165,
        render: (value: string) => formatDateTime(value),
      },
    ],
    [],
  );

  const handleChange: TableProps<WeatherRecord>["onChange"] = (pagination) => {
    setPage(pagination.current ?? 1);
    setPageSize(pagination.pageSize ?? DEFAULT_PAGE_SIZE);
  };

  const clearFilters = () => {
    setCity(null);
    setRange(null);
    resetPage();
  };

  return (
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      <Space wrap size={10} style={{ width: "100%", justifyContent: "space-between" }}>
        <Space wrap size={10}>
          <Select
            style={{ minWidth: 180 }}
            placeholder="Ciudad"
            showSearch
            value={city ?? ""}
            options={[{ label: "Todas las ciudades", value: "" }, ...cities.map((name) => ({ label: name, value: name }))]}
            filterOption={(search, option) =>
              String(option?.value ?? "").toLowerCase().includes(search.trim().toLowerCase())
            }
            onChange={(value: string | undefined) => {
              setCity(value ? value : null);
              resetPage();
            }}
          />
          <DatePicker.RangePicker
            allowClear
            placeholder={["Desde", "Hasta"]}
            value={range}
            format={DATE_PARAM_FORMAT}
            onChange={(dates) => {
              setRange(dates ? [dates[0], dates[1]] : null);
              resetPage();
            }}
          />
          <Button onClick={clearFilters} disabled={!city && !range && page === 1}>
            Limpiar
          </Button>
        </Space>
        <Space size={10}>
          <Button
            icon={<ReloadOutlined />}
            onClick={() => void history.refetch()}
            loading={history.isFetching}
          >
            Refrescar
          </Button>
          <Button type="primary" icon={<DownloadOutlined />} href={exportUrl}>
            Exportar CSV
          </Button>
        </Space>
      </Space>

      {history.isError && (
        <Alert
          type="error"
          showIcon
          message="No se pudo cargar el histórico"
          description={errorMessage(history.error)}
          action={
            <Button size="small" onClick={() => void history.refetch()}>
              Reintentar
            </Button>
          }
        />
      )}

      <Table<WeatherRecord>
        rowKey="id"
        size="small"
        columns={columns}
        dataSource={history.data?.results ?? []}
        loading={history.isPending || (history.isFetching && history.isPlaceholderData)}
        onChange={handleChange}
        scroll={{ x: 990 }}
        pagination={{
          current: page,
          pageSize,
          total: history.data?.count ?? 0,
          showSizeChanger: true,
          pageSizeOptions: PAGE_SIZE_OPTIONS,
          showTotal: (total, bounds) => `${bounds[0]}-${bounds[1]} de ${total}`,
        }}
      />
    </Space>
  );
}
