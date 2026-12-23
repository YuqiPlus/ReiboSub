function text(value) {
  return typeof value === 'string' ? value.trim() : ''
}

export function taskDisplayTitle(task) {
  return [task?.result?.title, task?.result?.probe?.title, task?.title, task?.payload?.title,
    task?.payload?.url, task?.url].map(text).find(Boolean) || (task?.id ? `任务 ${task.id}` : '字幕任务')
}

function glossaryPath(task) {
  return text(task?.question?.glossary_path || task?.result?.glossary_path
    || task?.stages?.glossary?.glossary_path
    || task?.stage_items?.find(stage => stage.id === 'glossary')?.glossary_path)
}

export function consoleTaskIdentity({ view, session, sessions = [], tasks = [], path = '', newTask = false }) {
  let selected = null
  if (view === 'agent' && !newTask) selected = session
  if (view === 'glossary' && text(path)) {
    // Match the open file, not whichever task last returned a polling response.
    selected = [session, ...sessions, ...tasks].find(task => task && glossaryPath(task) === text(path))
  }
  return selected ? { title: taskDisplayTitle(selected), id: text(selected.id) } : null
}
