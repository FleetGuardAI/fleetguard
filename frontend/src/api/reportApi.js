import analyticsApi from './analyticsApi';

/**
 * Legacy compatibility facade delegating directly to the real /api/v1/analytics backend.
 */
export async function getFleetReportData(params = {}) {
  return analyticsApi.getOverview(params);
}

export async function exportReport(format = 'PDF', type = 'EXECUTIVE_BUSINESS', params = {}) {
  const { blob, filename } = await analyticsApi.downloadInstantExport(format, {
    template_code: type,
    ...params,
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  return { filename };
}

export const reportApi = {
  getFleetReportData,
  exportReport,
};
