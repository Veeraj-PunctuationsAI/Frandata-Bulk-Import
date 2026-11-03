import api from "../lib/axios";
import { SystemSetting } from "../types";

function parseSetting(s: any): SystemSetting {
  const raw = s.SettingValue ?? s.setting_value ?? s.value ?? null;
  let value: any = raw;
  const dtype = s.DataType ?? s.data_type ?? "";
  if (dtype === "boolean") {
    value = raw === true || raw === "true" || raw === "1";
  } else if (dtype === "number") {
    const n = Number(raw);
    value = Number.isNaN(n) ? raw : n;
  }
  return {
    key:         s.SettingKey ?? s.setting_key ?? s.key,
    value,
    description: s.Description ?? s.description,
  };
}

export const settingsService = {
  getSettings: async (): Promise<SystemSetting[]> => {
    const res = await api.get("/settings/");
    const data = res.data || [];
    return data.map(parseSetting);
  },

  updateSetting: async (key: string, value: any): Promise<SystemSetting> => {
    const payload = { SettingValue: String(value) };
    const res = await api.patch(`/settings/${key}`, payload);
    return parseSetting(res.data);
  },
};
