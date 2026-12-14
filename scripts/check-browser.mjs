import { readFileSync } from 'node:fs';
const engine = await import(process.argv[2]);
const cases = JSON.parse(readFileSync(0, 'utf8'));
function binding(term) {
  if (term.termType === 'Quad')
    return ['Quad', binding(term.subject), binding(term.predicate), binding(term.object)];
  if (term.termType === 'NamedNode') return [term.termType, term.value];
  return [
    term.termType,
    term.value,
    term.datatype?.value || '',
    term.language || '',
    term.direction || '',
  ];
}
function test({ rules, kind, data, goal }) {
  let stage = 'syntax';
  try {
    const rs = engine.buildAST(rules);
    if (kind.includes('Syntax')) return { stage: 'passed' };
    stage = 'wellformed';
    const validation = engine.validateSRL(rules);
    if (!validation.isWellFormed) throw Error(validation.messages.map((x) => x.message).join('; '));
    if (kind.includes('WellFormedness')) return { stage: 'passed' };
    stage = 'stratification';
    engine.stratifyRules(rs.rules);
    if (kind.includes('Stratification')) return { stage: 'passed' };
    stage = 'evaluation';
    if (goal)
      return {
        stage: 'passed',
        bindings: engine
          .query(rs, data, goal)
          .map((row) => Object.fromEntries(Object.entries(row).map(([k, v]) => [k, binding(v)]))),
      };
    const result = engine.executeRules(rs, data);
    if (result.errors.length) throw Error(result.errors.join('; '));
    return {
      stage: 'passed',
      result: result.inferredTriples.map((x) => x.quadString + ' .').join('\n'),
    };
  } catch (e) {
    return { stage, error: String(e.message) };
  }
}
process.stdout.write(JSON.stringify(cases.map(test)));
