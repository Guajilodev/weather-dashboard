import { PlusOutlined } from "@ant-design/icons";
import { Select, Spin, Tag } from "antd";
import type { SelectProps } from "antd";
import { useMemo, useState } from "react";

import { useCitySearch } from "../hooks/useCitySearch";
import { foldAccents } from "../lib/format";
import { CITY_PALETTE } from "../lib/geo";

interface Props {
  cities: string[];
  selected: string[];
  maxPerRequest: number;
  loading: boolean;
  onChange: (cities: string[]) => void;
}

interface CityOption {
  value: string;
  label: string;
  subtitle?: string;
}

export default function CitySelectors({
  cities,
  selected,
  maxPerRequest,
  loading,
  onChange,
}: Props) {
  const [searchText, setSearchText] = useState("");
  const searchQuery = useCitySearch(searchText);
  const query = searchText.trim();
  const isSearching = query.length >= 2;

  const options = useMemo<CityOption[]>(() => {
    const seen = new Set<string>();
    const list: CityOption[] = [];

    const addOption = (name: string, subtitle?: string) => {
      const key = name.toLowerCase();
      if (seen.has(key)) {
        return;
      }
      seen.add(key);
      list.push({ value: name, label: name, subtitle });
    };

    const foldedQuery = foldAccents(query);
    for (const city of cities) {
      if (!isSearching || foldAccents(city).includes(foldedQuery)) {
        addOption(city);
      }
    }

    if (isSearching && searchQuery.data?.results) {
      for (const item of searchQuery.data.results) {
        const meta = [item.state, item.country].filter(Boolean).join(", ");
        addOption(item.name, meta || undefined);
      }
    }

    return list;
  }, [cities, isSearching, query, searchQuery.data?.results]);

  const tagRender: NonNullable<SelectProps["tagRender"]> = ({
    label,
    value,
    closable,
    onClose,
  }) => {
    const index = selected.findIndex(
      (item) => item.toLowerCase() === String(value).toLowerCase(),
    );
    const color = CITY_PALETTE[(index >= 0 ? index : 0) % CITY_PALETTE.length];

    return (
      <Tag
        className="city-selector-tag"
        closable={closable}
        onClose={onClose}
        onMouseDown={(event) => {
          event.preventDefault();
          event.stopPropagation();
        }}
        style={{ borderColor: color }}
      >
        <span
          className="city-color-dot"
          style={{ backgroundColor: color }}
          aria-hidden="true"
        />
        <span>{label}</span>
      </Tag>
    );
  };

  return (
    <Select<string[], CityOption>
      mode="multiple"
      showSearch
      className="city-selector-input"
      style={{ width: "100%" }}
      placeholder={`Elige o busca hasta ${maxPerRequest} ciudades (ej. Medellín, Tokio)…`}
      loading={loading || (isSearching && searchQuery.isFetching)}
      maxCount={maxPerRequest}
      value={selected}
      searchValue={searchText}
      onSearch={setSearchText}
      onBlur={() => setSearchText("")}
      options={options}
      filterOption={false}
      tagRender={tagRender}
      optionRender={(option) => (
        <div className="city-option-row">
          <span className="city-option-name">{option.data.label}</span>
          {option.data.subtitle && (
            <span className="city-option-meta">{option.data.subtitle}</span>
          )}
        </div>
      )}
      suffixIcon={<PlusOutlined />}
      notFoundContent={
        isSearching && searchQuery.isFetching ? (
          <Spin size="small" />
        ) : isSearching ? (
          "No se encontraron ciudades"
        ) : (
          "Escribe al menos 2 letras para buscar"
        )
      }
      onChange={(values) => {
        setSearchText("");
        onChange(values);
      }}
    />
  );
}
