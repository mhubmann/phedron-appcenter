import React from 'react';
import type { SimulationRun } from '../types/api';

interface RunHistoryViewProps {
  runs: SimulationRun[];
  onInspectRun: (run: SimulationRun) => void;
  onRefresh: () => void;
  loading: boolean;
}

export const RunHistoryView: React.FC<RunHistoryViewProps> = ({
  runs,
  onInspectRun,
  onRefresh,
  loading,
}) => {
  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 border-b border-slate-200 pb-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="text-xs font-medium text-slate-500">Audit &amp; Telemetry</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
            Simulation Run History
          </h1>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={loading}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 transition-colors whitespace-nowrap shrink-0"
        >
          {loading ? 'Refreshing...' : 'Refresh Runs'}
        </button>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
        {runs.length === 0 ? (
          <div className="px-6 py-12 text-center text-sm text-slate-500">
            No simulation runs recorded yet. Launch a run from the Order Manager control panel.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-xs text-slate-500 border-b border-slate-200">
                <tr>
                  <th className="px-4 py-3 font-medium">Started</th>
                  <th className="px-4 py-3 font-medium">Region</th>
                  <th className="px-4 py-3 font-medium">Business</th>
                  <th className="px-4 py-3 font-medium">Mode</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium text-right">Confirmed</th>
                  <th className="px-4 py-3 font-medium text-right">Aborted</th>
                  <th className="px-4 py-3 font-medium text-right">Timeslot Adj.</th>
                  <th className="px-4 py-3 font-medium text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {runs.map((run) => (
                  <tr key={run.id} className="hover:bg-slate-50">
                    <td className="px-4 py-3 font-mono text-xs tabular-nums text-slate-600 whitespace-nowrap">
                      {new Date(run.started_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-3 text-slate-900 whitespace-nowrap">
                      {run.area_profile_name ?? `Profile #${run.area_profile_id}`}
                    </td>
                    <td className="px-4 py-3 text-slate-700 whitespace-nowrap">
                      {run.business_profile_name ?? 'Food'}
                      <span className="ml-1.5 font-mono text-[11px] text-slate-500">
                        ({run.average_order_lines}L +{run.outlier_exceed_percentage}%)
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600 whitespace-nowrap">
                      {run.mode} · c={run.concurrency}
                    </td>
                    <td
                      className={`px-4 py-3 text-xs font-semibold uppercase whitespace-nowrap ${
                        run.status === 'completed'
                          ? 'text-emerald-700'
                          : run.status === 'failed' || run.status === 'cancelled'
                            ? 'text-red-700'
                            : 'text-amber-700'
                      }`}
                    >
                      {run.status}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-right tabular-nums text-slate-900">
                      {run.completed_orders} / {run.target_orders}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-right tabular-nums text-slate-600">
                      {run.aborted_orders}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-right tabular-nums text-blue-700">
                      {run.timeslot_adjustments}
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => onInspectRun(run)}
                        className="text-xs font-medium text-blue-600 hover:text-blue-800 hover:underline"
                      >
                        Inspect Log
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
