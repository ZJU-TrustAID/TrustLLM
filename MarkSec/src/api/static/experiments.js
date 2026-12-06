/* Build the configuration snapshot shared with the Hub. */
window.MarksecExperiments = (() => {
  const clone=value=>JSON.parse(JSON.stringify(value));
  function snapshot(live, runtime) {
    if(!runtime?.models?.default) throw new Error(t("error.select_model"));
    const entry=runtime.models.default;
    if(!(entry.source==='hf' ? entry.repo : entry.path)?.trim()) throw new Error(t("record.error_fill_model"));
    const common={lang:lang(),device:runtime.env.device,dtype:runtime.env.dtype,seed:Number(runtime.env.seed)};
    const chapter_params={prompt:live.prompt.trim(),watermark:live.defense,attack:live.attack,
      ...live.defenses[live.defense],...(live.attacks[live.attack] || {})};
    if(!chapter_params.prompt) throw new Error(t("record.error_enter_prompt"));
    if(!Number.isInteger(common.seed) || Object.values(chapter_params).some(v=>typeof v==='number'&&!Number.isFinite(v))) throw new Error(t("record.error_params"));
    return clone({version:1,chapter:7,toolkit:'marksec',common,models:{default:{source:entry.source,
      ...(entry.source==='hf'?{repo:entry.repo.trim()}:{path:entry.path.trim()}),...(entry.extra?.revision?{extra:{revision:entry.extra.revision}}:{})}},chapter_params});
  }
  return {snapshot};
})();
