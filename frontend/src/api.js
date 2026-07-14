export async function responseMessage(response) {
  const text = await response.text();
  try {
    const data = JSON.parse(text);
    return data.detail || text;
  } catch {
    return text;
  }
}
