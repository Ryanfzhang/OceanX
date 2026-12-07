import {describe, expect, it} from 'vitest';

import {markPayload, parseLibrary, summarizeUpdate} from './research-library.js';

const lesson = {id: 'L001', skill: 'research-trajectory-planning', role: 'coordinator', status: 'active', human: 'right',
  text: 'Test a rival mechanism before deepening one.', applies_when: 'two drivers remain plausible', shown: true,
  tasks_shown: 4, tasks_cited: 1, evidence_tasks: {supporting: [{task_key: 'k1', question: 'Q1'}, {question: 'no key'}], counter: []}};
const libraryResult = {library: {
  skills: [{name: 'research-trajectory-planning', about: 'which follow-ups were worth asking', limit: 4, reader: 'coordinator',
    lessons: [lesson, {id: '../etc', text: 'not a lesson id'}]},
  {name: 'ocean-analysis-design', about: 'baselines', limit: 6, reader: 'expert', lessons: []}],
  retired: [{...lesson, id: 'L002', status: 'retired', human: 'wrong', retired_reason: 'marked wrong by the owner'},
    {...lesson, id: 'L003', status: 'retired', human: null, retired_reason: 'contradicted'}],
  tools: [{name: 'weighted_mean', signature: 'weighted_mean(array, weights, *, dims)', summary: 'Named-dimension mean.', source: 'packaged',
    status: 'listed', shown: true, human: null, stats: {tasks: 12, tasks_called: 5, calls: 9, idle: 0}},
  {name: 'anomaly', signature: 'anomaly(array, baseline, *, dim)', summary: 'Difference from a baseline.', source: 'learned', status: 'retired',
    shown: false, human: 'wrong', reason: 'marked wrong by the owner', code: 'def anomaly(): ...', test: 'assert True', stats: {}},
  {name: 'bad name'}],
  changes: [{at: '2026-10-02T01:00:00+00:00', lesson: 'L001', change: 'added', by: 'meta-agent', reason: 'seen in three tasks'}],
  tool_changes: [{at: '2026-10-02T02:00:00+00:00', tool: 'anomaly', change: 'marked wrong', by: 'desktop user'}, {at: 'x', change: 'no tool'}],
  checks: [{name: 'no_axis_labels', status: 'trial', human: null, summary: 'Panels whose axes both lack a label.',
    code: 'def no_axis_labels(figure): ...', test: 'def bad(): ...', stats: {tasks: 2, fired: 0, fixed: 0, trial_fired: 3, kept: 2, idle: 0},
    evidence: {notes: ['The maps have no axis labels.'], figures: ['outputs/fig4.pdf'], by_person: true}},
  {name: 'old_check', status: 'retired', human: 'wrong', reason: 'marked wrong by the owner', stats: {}}, {name: '../x'}],
  check_changes: [{at: '2026-10-03T00:00:00+00:00', check: 'no_axis_labels', change: 'added', by: 'meta-agent'}],
  limits: {max_words: 40, max_condition_words: 25, min_support: 3},
  version: 'lessons@abc+tools@def', digests: 12, last_reviewed_at: '2026-10-02T01:00:00+00:00',
}};

describe('research library', () => {
  it('keeps tool examples, source questions and actual calls distinct', () => {
    const task = {task_key: 'key1', question: 'Where did the sea cool?'};
    const library = parseLibrary({library: {tools: [
      {name: 'check_dims', code: 'def check_dims(a, dims): ...', example: 'assert ao.check_dims(a, dims) is a',
        usage_tasks: [{...task, calls: 2}, {...task, calls: 0}, {calls: 3}]},
      {name: 'anomaly', source: 'learned', evidence: {replaces: ['difference']}, source_tasks: [task]},
    ]}})!;
    expect(library.tools[0]).toMatchObject({code: 'def check_dims(a, dims): ...', example: 'assert ao.check_dims(a, dims) is a',
      sourceTasks: [], usageTasks: [{...task, calls: 2}], test: ''});
    expect(library.tools[1]).toMatchObject({sourceTasks: [task], replaces: ['difference'], usageTasks: [], example: ''});
  });

  it('parses lessons by skill, tools and changes defensively', () => {
    const library = parseLibrary(libraryResult)!;
    expect(library.skills.map((skill) => [skill.name, skill.limit, skill.reader, skill.lessons.length])).toEqual([
      ['research-trajectory-planning', 4, 'coordinator', 1], ['ocean-analysis-design', 6, 'expert', 0]]);
    const [kept] = library.skills[0].lessons;
    expect([kept.id, kept.active, kept.shown, kept.human, kept.tasksShown, kept.tasksCited]).toEqual(['L001', true, true, 'right', 4, 1]);
    // A skill keeps every lesson that passed and shows a task its best few: the others say so.
    const full = parseLibrary({library: {skills: [{name: 'ocean-analysis-design', limit: 1, lessons: [lesson, {...lesson, id: 'L009', shown: false}]}]}})!;
    expect(full.skills[0].lessons.map((item) => [item.id, item.active, item.shown])).toEqual([['L001', true, true], ['L009', true, false]]);
    expect(kept.evidence_tasks.supporting).toEqual([{task_key: 'k1', question: 'Q1'}]);
    // Retired lessons are listed newest first, with why they went.
    expect(library.retired.map((item) => [item.id, item.active, item.human, item.retiredReason])).toEqual([
      ['L003', false, null, 'contradicted'], ['L002', false, 'wrong', 'marked wrong by the owner']]);
    expect(library.tools.map((tool) => [tool.name, tool.learned, tool.shown, tool.tasks, tool.tasksCalled, tool.calls])).toEqual([
      ['weighted_mean', false, true, 12, 5, 9], ['anomaly', true, false, 0, 0, 0]]);
    expect(library.tools[1].code).toBe('def anomaly(): ...');
    expect(library.changes.map((change) => [change.kind, change.item, change.change])).toEqual([
      ['check', 'no_axis_labels', 'added'], ['tool', 'anomaly', 'marked wrong'], ['lesson', 'L001', 'added']]);
    // A check on trial says what it would have found; a retired one says why it went.
    expect(library.checks.map((check) => [check.name, check.status, check.tasks, check.trialFired, check.kept, check.byPerson])).toEqual([
      ['no_axis_labels', 'trial', 2, 3, 2, true], ['old_check', 'retired', 0, 0, 0, false]]);
    expect([library.checks[0].notes, library.checks[0].figures, library.checks[1].reason]).toEqual([
      ['The maps have no axis labels.'], ['outputs/fig4.pdf'], 'marked wrong by the owner']);
    expect([library.version, library.digests, library.minSupport]).toEqual(['lessons@abc+tools@def', 12, 3]);
    expect(parseLibrary({})).toBeNull();
    expect(parseLibrary({library: {}})).toMatchObject({skills: [], tools: [], checks: [], changes: [], version: null, minSupport: 3});
  });

  it('summarises what an update did', () => {
    expect(summarizeUpdate({})).toBeNull();
    expect(summarizeUpdate({update: {
      consolidation: {digested: 3}, tool_usage: {tasks_counted: 3, removed: ['small_sample']},
      lessons: {changes: [{lesson: 'L001', change: 'added'}], rejected: [{reason: 'too long'}], skills_reviewed: 6, questions: 4, new_tasks: 3},
      tools: {created: ['area_mean'], rejected: [{name: 'x', reason: 'test failed'}], candidates: 2, new_tasks: 3},
    }})).toEqual({digested: 3, reviewed: true, questions: 4, tasksLeft: 0, lessonChanges: 1, toolsAdded: ['area_mean'], toolsRemoved: ['small_sample'],
      checksAdded: [], checksChanged: [], refused: 2});
    // A note on a delivered figure is enough for the check step to run, and its results are reported.
    expect(summarizeUpdate({update: {check_usage: {tasks_counted: 1, changed: ['bare_axes']},
      checks: {created: ['no_axis_labels'], rejected: [{name: 'x', reason: 'fires on a correct figure'}], notes: 1, new_notes: 1}}}))
      .toMatchObject({reviewed: true, checksAdded: ['no_axis_labels'], checksChanged: ['bare_axes'], refused: 1});
    // Nothing finished since the last update: the meta-agent was not asked. The backend still
    // reports both steps, each with the number of finished tasks that were new to it.
    const quiet = {changes: [], rejected: [], skills_reviewed: 0, questions: 2, new_tasks: 0, tasks_left: 0};
    expect(summarizeUpdate({update: {consolidation: {digested: 0}, tool_usage: {removed: []}, lessons: quiet,
      tools: {created: [], rejected: [], candidates: 0, new_tasks: 0}}})).toMatchObject({reviewed: false, questions: 2, lessonChanges: 0});
    // A tool step that got no readable reply is tried again although the lessons have nothing new;
    // and a review whose prompt could not hold every task says how many are left.
    expect(summarizeUpdate({update: {lessons: quiet, tools: {created: ['area_mean'], rejected: [{name: '', reason: 'could not be read', round: 1, reply: '...'}],
      candidates: 4, new_tasks: 4}}})).toMatchObject({reviewed: true, toolsAdded: ['area_mean'], refused: 1});
    expect(summarizeUpdate({update: {lessons: {...quiet, skills_reviewed: 6, new_tasks: 12, tasks_left: 2}}})).toMatchObject({reviewed: true, tasksLeft: 2});
  });

  it('marks one lesson, tool or check right or wrong', () => {
    expect(markPayload('lesson', 'L001', 'wrong')).toEqual({kind: 'lesson', id: 'L001', verdict: 'wrong'});
    expect(markPayload('tool', 'weighted_mean', 'right')).toEqual({kind: 'tool', id: 'weighted_mean', verdict: 'right'});
    expect(markPayload('check', 'no_axis_labels', 'right')).toEqual({kind: 'check', id: 'no_axis_labels', verdict: 'right'});
  });
});
