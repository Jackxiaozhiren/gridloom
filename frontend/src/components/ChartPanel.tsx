import { useEffect, useMemo, useRef, useState } from "react";
import { BarChart, LineChart, ScatterChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsOption } from "echarts";

echarts.use([BarChart, LineChart, ScatterChart, GridComponent, TooltipComponent, CanvasRenderer]);
import type { Snapshot, TestResultData } from "../types";

interface Props {
  snapshot: Snapshot | null;
  liveTest?: TestResultData | null;
  liveForecast?: Snapshot["forecast"]["result"] | null;
}

function Chart({ option, height }: { option: EChartsOption; height: number }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current) return;
    const chart = echarts.init(ref.current, undefined, { renderer: "canvas" });
    chart.setOption(option);
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(ref.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [option]);
  return <div className="chart" style={{ height }} ref={ref} />;
}

function HypothesisCard({ result }: { result: TestResultData }) {
  const rows: Array<[string, string]> = [
    ["Test", result.name],
    ["p value", result.p_value.toExponential(3)],
    ["BH-FDR q", (result.adjusted_p_value ?? result.p_value).toExponential(3)],
    ["Effect size", result.effect_size.toFixed(3)],
    [
      "95% CI",
      result.ci_low === null || result.ci_low === undefined
        ? "—"
        : `${result.ci_low.toFixed(3)} to ${Number(result.ci_high).toFixed(3)}`,
    ],
  ];
  return (
    <div className="stat-card">
      <div className="card-label">Hypothesis test</div>
      <div className="stat-grid">
        {rows.map(([label, value]) => (
          <div key={label}>
            <span className="muted">{label}</span>
            <strong className="mono">{value}</strong>
          </div>
        ))}
      </div>
      <p className="reason">{result.reason}</p>
    </div>
  );
}

export function ChartPanel({ snapshot, liveTest, liveForecast }: Props) {
  const [sample, setSample] = useState(0);
  const test = useMemo<TestResultData | null>(() => {
    if (liveTest) return liveTest;
    if (!snapshot) return null;
    const hypothesis = snapshot.hypothesis as {
      result: TestResultData | { omnibus: TestResultData };
    };
    return "omnibus" in hypothesis.result ? hypothesis.result.omnibus : hypothesis.result;
  }, [liveTest, snapshot]);
  const forecast = liveForecast ?? snapshot?.forecast.result ?? null;

  const forecastOption = useMemo<EChartsOption>(() => {
    const points = forecast?.points ?? [];
    const actual = points.map((point) => point.actual);
    const predicted = points.map((point) => point.predicted);
    const lower = points.map((point) => point.lower);
    const band = points.map((point) => point.upper - point.lower);
    return {
      grid: { left: 44, right: 12, top: 24, bottom: 28 },
      tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: points.map((point) => point.step) },
      yAxis: { type: "value", scale: true, axisLabel: { fontSize: 10 } },
      series: [
        {
          name: "lower",
          type: "line",
          stack: "band",
          data: lower,
          symbol: "none",
          lineStyle: { opacity: 0 },
          areaStyle: { color: "transparent" },
          silent: true,
        },
        {
          name: `${Math.round((forecast?.target_coverage ?? 0.9) * 100)}% interval`,
          type: "line",
          stack: "band",
          data: band,
          symbol: "none",
          lineStyle: { opacity: 0 },
          areaStyle: { color: "rgba(31, 111, 95, 0.15)" },
          silent: true,
        },
        {
          name: "predicted",
          type: "line",
          data: predicted,
          symbol: "none",
          smooth: true,
          lineStyle: { width: 2, color: "#1f6f5f" },
        },
        {
          name: "actual",
          type: "line",
          data: actual,
          symbol: "none",
          lineStyle: { width: 1, color: "#8a8f98", type: "dashed" },
        },
      ],
    };
  }, [forecast]);

  const importanceOption = useMemo<EChartsOption>(() => {
    const items = [...(snapshot?.model.global_importance ?? [])].reverse().slice(0, 10);
    return {
      grid: { left: 128, right: 24, top: 8, bottom: 20 },
      xAxis: { type: "value" },
      yAxis: { type: "category", data: items.map((item) => item.feature), axisLabel: { fontSize: 10 } },
      series: [
        {
          type: "bar",
          data: items.map((item) => item.importance),
          itemStyle: { color: "#1f6f5f" },
          barMaxWidth: 14,
        },
      ],
    };
  }, [snapshot]);

  const beeswarmOption = useMemo<EChartsOption>(() => {
    const model = snapshot?.model;
    if (!model) return {};
    const features = model.feature_names.slice(0, 8);
    const data: Array<[number, number, string]> = [];
    model.shap_values.slice(0, 18).forEach((row, sampleIndex) => {
      features.forEach((feature, featureIndex) => {
        data.push([row[featureIndex] ?? 0, featureIndex, `${feature} · sample ${sampleIndex + 1}`]);
      });
    });
    return {
      grid: { left: 128, right: 16, top: 8, bottom: 24 },
      tooltip: { formatter: (params: any) => params.data[2] },
      xAxis: { type: "value", name: "SHAP", nameTextStyle: { fontSize: 10 } },
      yAxis: { type: "category", data: features, axisLabel: { fontSize: 10 } },
      series: [
        {
          type: "scatter",
          data,
          symbolSize: 5,
          itemStyle: { color: "rgba(31, 111, 95, 0.55)" },
        },
      ],
    };
  }, [snapshot]);

  const waterfallOption = useMemo<EChartsOption>(() => {
    const model = snapshot?.model;
    if (!model) return {};
    const row = model.shap_values[sample] ?? [];
    const items = model.feature_names.map((feature, index) => ({
      feature,
      value: row[index] ?? 0,
    }));
    return {
      grid: { left: 128, right: 24, top: 8, bottom: 20 },
      xAxis: { type: "value" },
      yAxis: {
        type: "category",
        data: items.map((item) => item.feature),
        axisLabel: { fontSize: 10 },
      },
      series: [
        {
          type: "bar",
          data: items.map((item) => ({
            value: item.value,
            itemStyle: { color: item.value >= 0 ? "#1f6f5f" : "#b25c4a" },
          })),
          barMaxWidth: 14,
        },
      ],
    };
  }, [snapshot, sample]);

  if (!snapshot && !liveTest && !liveForecast) {
    return <section className="panel chart-panel"><p className="muted">Select a dataset to load real statistics.</p></section>;
  }

  const conservation = snapshot
    ? Math.max(
        ...snapshot.model.shap_values.map(
          (row, index) =>
            Math.abs(
              snapshot.model.base_value +
                row.reduce((sum, value) => sum + value, 0) -
                snapshot.model.raw_predictions[index],
            ),
        ),
      )
    : 0;

  return (
    <section className="panel chart-panel">
      <header className="panel-head">
        <div>
          <h2>Analysis</h2>
          <p className="muted">Real engine output · no invented metrics</p>
        </div>
      </header>
      {test && <HypothesisCard result={test} />}

      {forecast && (
        <div className="chart-block">
          <div className="chart-title">
            <span>Conformal forecast</span>
            <span className="mono muted">
              {forecast.selected_model} · coverage {forecast.empirical_coverage.toFixed(3)}
            </span>
          </div>
          <Chart option={forecastOption} height={210} />
          <div className="score-table">
            <div className="score-row head">
              <span>Model</span><span>sMAPE</span><span>RMSE</span>
            </div>
            {forecast.scores.map((score) => (
              <div className={`score-row ${score.name === forecast.selected_model ? "selected" : ""}`} key={score.name}>
                <span>{score.name}</span>
                <span className="mono">{score.smape.toFixed(2)}</span>
                <span className="mono">{score.rmse.toFixed(2)}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {snapshot && (
        <div className="chart-block">
          <div className="chart-title">
            <span>TreeSHAP</span>
            <span className="mono muted">top: {snapshot.model.global_importance[0]?.feature}</span>
          </div>
          <Chart option={importanceOption} height={170} />
          <Chart option={beeswarmOption} height={170} />
          <div className="chart-title">
            <span>Waterfall sample</span>
            <label className="select-wrap">
              <span className="sr-only">Sample</span>
              <select value={sample} onChange={(event) => setSample(Number(event.target.value))}>
                {snapshot.model.shap_values.map((_row, index) => (
                  <option value={index} key={index}>#{index + 1}</option>
                ))}
              </select>
            </label>
          </div>
          <Chart option={waterfallOption} height={170} />
          <div className="conservation mono">
            base {snapshot.model.base_value.toFixed(4)} + Σ SHAP = prediction · max error {conservation.toExponential(2)}
          </div>
        </div>
      )}
    </section>
  );
}
