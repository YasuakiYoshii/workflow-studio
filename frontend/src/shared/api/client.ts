import { client } from '@/shared/api/gen/client.gen';

const baseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '';

client.setConfig({
  baseUrl,
});

export { client };
