import React, { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'
import { App } from 'antd'
import { call } from './bridge'

const editing = new Set(['Backspace', 'Delete', 'Enter', 'ArrowLeft', 'ArrowRight',
  'ArrowUp', 'ArrowDown', 'Home', 'End'])

// 由桌面浏览器处理输入法选词和粘贴。只转发已提交的文本。
export default forwardRef(function Keyboard({ frame, onActive, onInputSent }, ref) {
  const { message } = App.useApp()
  const field = useRef(null)
  const session = useRef(null)

  function release() {
    clearTimeout(session.current?.timer)
    session.current = null
    if (field.current) field.current.value = ''
    onActive(false)
  }

  useImperativeHandle(ref, () => ({
    focus(windowId) {
      release()
      session.current = { windowId, pending: [], busy: false, composing: false, started:performance.now() }
      field.current.focus({preventScroll:true})
      onActive(true)
    },
    cancel() { field.current?.blur() },
    refreshed(id) {
      const s = session.current
      if (!s) return
      if (id !== s.windowId || (!s.ready && performance.now() - s.started >= 2000)) {
        field.current.blur()
      } else if (!s.ready) {
        s.ready = true
        drain(s)
      }
    },
  }))
  useEffect(() => () => {
    clearTimeout(session.current?.timer)
    session.current = null
  }, [])

  async function drain(s) {
    if (session.current !== s || !s.ready || s.busy || !s.pending.length) return
    if (!frame.current || frame.current.window !== s.windowId || document.activeElement !== field.current) {
      field.current?.blur()
      return
    }
    s.busy = true
    try {
      await call('keyboard', { frame:frame.current, ...s.pending.shift() })
      if (session.current === s) onInputSent()
    } catch (err) {
      if (session.current === s) {
        field.current?.blur()
        message.warning(err.message)
      }
    } finally {
      s.busy = false
      drain(s)
    }
  }

  function enqueue(event) {
    const s = session.current
    if (!s || s.composing) return
    const last = s.pending.at(-1)
    if (event.text && last?.text) last.text += event.text
    else s.pending.push(event)
    if (!s.busy && !s.timer) {
      s.timer = setTimeout(() => { s.timer = null; drain(s) }, 35)
    }
  }

  function commit() {
    const input = field.current
    if (!input || session.current?.composing) return
    const text = input.value
    input.value = ''
    if (text) enqueue({text})
  }

  function keydown(e) {
    if (e.nativeEvent.isComposing || e.keyCode === 229 || session.current?.composing) return
    if (e.key === 'Escape') { field.current.blur(); return }
    if (e.metaKey || e.altKey || e.ctrlKey || !editing.has(e.key)) return
    e.preventDefault()
    if (e.key !== 'Enter' || !e.repeat) enqueue({key:e.key})
  }

  return <textarea tabIndex={-1} className="android-keyboard" aria-label="模拟器键盘"
    ref={field} autoCorrect="off" autoComplete="off" autoCapitalize="off" spellCheck={false}
    onBlur={release} onKeyDown={keydown}
    onCompositionStart={() => { if (session.current) session.current.composing = true }}
    onCompositionEnd={() => {
      const s = session.current
      if (!s) return
      s.composing = false
      setTimeout(() => { if (session.current === s) commit() }, 0)
    }}
    onInput={e => { if (!e.nativeEvent.isComposing) commit() }}
    onPaste={e => {
      e.preventDefault()
      const text = e.clipboardData.getData('text/plain')
      if (text) enqueue({text})
    }}/>
})
