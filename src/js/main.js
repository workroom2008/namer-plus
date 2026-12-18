// noinspection ES6UnusedImports
// eslint-disable-next-line no-unused-vars
import { Modal, Popover } from 'bootstrap'

import $ from 'jquery'
import 'datatables.net-bs5'
import 'datatables.net-colreorder-bs5'
import 'datatables.net-buttons/js/buttons.colVis'
import 'datatables.net-buttons-bs5'
import 'datatables.net-responsive'
import 'datatables.net-responsive-bs5'
import 'datatables.net-fixedheader'
import 'datatables.net-fixedheader-bs5'
import { escape } from 'lodash'

import { Helpers } from './helpers'
import './themes'

window.jQuery = $

const filesResult = $('#filesResult')
const tableButtons = $('#tableButtons')
const resultForm = $('#searchResults .modal-body')
const resultFormTitle = $('#modalSearchResultsLabel span')
const logForm = $('#logFile .modal-body')
const logFormTitle = $('#modalLogsLabel span')
const searchForm = $('#searchForm')
const searchButton = $('#searchForm .modal-footer .search')
const phashButton = $('#searchForm .modal-footer .phash')
const queryInput = $('#queryInput')
const queryType = $('#queryType')
const deleteFile = $('#deleteFile')
const queueSize = $('#queueSize')
const refreshFiles = $('#refreshFiles')
const deleteButton = $('#deleteButton')

let modalButton

searchButton.on('click', function () {
  resultForm.html(Helpers.getProgressBar())

  const data = {
    query: queryInput.val(),
    file: queryInput.data('file'),
    type: queryType.val()
  }

  const title = escape(`(${data.file}) [${data.query}]`)
  resultFormTitle.html(title)
  resultFormTitle.attr('title', title)

  Helpers.request('./api/v1/get_search', data, function (data) {
    Helpers.render('searchResults', data, resultForm, function (selector) {
      Helpers.initTooltips(selector)
    })
  })
})

phashButton.on('click', function () {
  resultForm.html(Helpers.getProgressBar())

  const data = {
    file: queryInput.data('file'),
    type: queryType.val()
  }

  const title = escape(`(${data.file})`)
  resultFormTitle.html(title)
  resultFormTitle.attr('title', title)

  Helpers.request('./api/v1/get_phash', data, function (data) {
    Helpers.render('searchResults', data, resultForm, function (selector) {
      Helpers.initTooltips(selector)
    })
  })
})

queryInput.on('keyup', function (e) {
  if (e.which === 13) {
    searchButton.click()
  }
})

filesResult.on('click', '.match', function () {
  modalButton = $(this)
  const query = modalButton.data('query')
  const file = modalButton.data('file')
  queryInput.val(query)
  queryInput.data('file', file)
})

filesResult.on('click', '.log', function () {
  logForm.html(Helpers.getProgressBar())
  modalButton = $(this)
  const data = {
    file: modalButton.data('file')
  }

  const title = escape(`[${data.file}]`)

  logFormTitle.html(title)
  logFormTitle.attr('title', title)

  Helpers.request('./api/v1/read_failed_log', data, function (data) {
    Helpers.render('logFile', data, logForm, function (selector) {
      Helpers.initTooltips(selector)
    })
  })
})

filesResult.on('click', '.delete', function () {
  modalButton = $(this)
  const file = modalButton.data('file')
  deleteFile.val(file)
  deleteFile.data('file', file)
})

refreshFiles.on('click', function () {
  Helpers.refreshFiles(filesResult, tableButtons, $(this).data('target'))
  if (queueSize) {
    Helpers.updateQueueSize(queueSize)
  }
})

searchForm.on('shown.bs.modal', function () {
  queryInput.focus()
})

resultForm.on('click', '.rename', rename)
logForm.on('click', '.rename', rename)

deleteButton.on('click', function () {
  const data = {
    file: deleteFile.data('file')
  }

  Helpers.request('./api/v1/delete', data, function () {
    Helpers.removeRow(modalButton)
  })
})

function rename () {
  const data = {
    file: $(this).data('file'),
    scene_id: $(this).data('scene-id')
  }

  Helpers.request('./api/v1/rename', data, function () {
    Helpers.removeRow(modalButton)
  })
}

Helpers.setTableSort(filesResult, tableButtons)

if (queueSize) {
  Helpers.updateQueueSize(queueSize)
  setInterval(function () {
    Helpers.updateQueueSize(queueSize)
  }, 5000)
}

// 设置页：保存、翻译模型列表、测试连接、密码显隐（仅设置页存在这些元素）
const settingsForm = $('#settingsForm')

if (settingsForm.length) {
  const settingsStatus = $('#settingsStatus')
  const saveStatus = $('#saveStatus')
  const translateStatus = $('#translateStatus')

  const fieldValue = function (name) {
    return settingsForm.find(`[data-field="${name}"]`).val()
  }

  const showSettingsStatus = function (ok, message) {
    settingsStatus
      .removeClass('d-none alert-success alert-danger')
      .addClass(ok ? 'alert-success' : 'alert-danger')
      .text(message)
    saveStatus.text(message)
    settingsStatus[0].scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }

  const showTranslateStatus = function (ok, message) {
    translateStatus
      .removeClass('text-success text-danger')
      .addClass(ok ? 'text-success' : 'text-danger')
      .text(message)
  }

  const requestErrorMessage = function (xhr, fallback) {
    return (xhr && xhr.responseJSON && xhr.responseJSON.message) || fallback
  }

  settingsForm.on('click', '.toggle-password', function () {
    const input = document.getElementById($(this).data('target'))
    const icon = $(this).find('i')
    if (input.type === 'password') {
      input.type = 'text'
      icon.attr('class', 'bi bi-eye-slash')
      $(this).attr('aria-label', '隐藏')
    } else {
      input.type = 'password'
      icon.attr('class', 'bi bi-eye')
      $(this).attr('aria-label', '显示')
    }
  })

  $('#saveSettings').on('click', function () {
    const button = $(this)
    const data = {}
    settingsForm.find('[data-field]').each(function () {
      const element = $(this)
      data[element.data('field')] = element.attr('type') === 'checkbox' ? element.prop('checked') : element.val()
    })

    button.prop('disabled', true).text('保存中…')
    Helpers.request('./api/v1/settings', data, function (res) {
      button.prop('disabled', false).text('保存设置')
      if (res && res.ok) {
        // 敏感字段保存后清空输入框，避免明文留在页面上
        settingsForm.find('input[type="password"][data-field]').val('')
        showSettingsStatus(true, res.message || '设置已保存，立即生效')
      } else {
        showSettingsStatus(false, (res && res.message) || '保存失败')
      }
    }, function (xhr) {
      button.prop('disabled', false).text('保存设置')
      showSettingsStatus(false, requestErrorMessage(xhr, '保存失败：网络或服务器错误'))
    })
  })

  $('#refreshModels').on('click', function () {
    const button = $(this)
    button.prop('disabled', true)
    showTranslateStatus(true, '正在获取模型列表…')
    const data = {
      base_url: fieldValue('translate_base_url'),
      api_key: fieldValue('translate_api_key')
    }
    Helpers.request('./api/v1/translate/models', data, function (res) {
      button.prop('disabled', false)
      if (res && res.ok) {
        const datalist = $('#translateModelList')
        datalist.empty()
        ;(res.models || []).forEach(function (model) {
          datalist.append($('<option>').attr('value', model))
        })
        showTranslateStatus(true, (res.message || '模型列表已更新') + '，点模型输入框即可选择，也可手动输入')
      } else {
        showTranslateStatus(false, (res && res.message) || '获取模型列表失败')
      }
    }, function (xhr) {
      button.prop('disabled', false)
      showTranslateStatus(false, requestErrorMessage(xhr, '获取模型列表失败：网络或服务器错误'))
    })
  })

  $('#testTranslate').on('click', function () {
    const button = $(this)
    button.prop('disabled', true).text('测试中…')
    showTranslateStatus(true, '正在测试连接…')
    const data = {
      engine: fieldValue('translate_engine'),
      base_url: fieldValue('translate_base_url'),
      api_key: fieldValue('translate_api_key'),
      model: fieldValue('translate_model')
    }
    Helpers.request('./api/v1/translate/test', data, function (res) {
      button.prop('disabled', false).text('测试连接')
      showTranslateStatus(Boolean(res && res.ok), (res && res.message) || '测试失败')
    }, function (xhr) {
      button.prop('disabled', false).text('测试连接')
      showTranslateStatus(false, requestErrorMessage(xhr, '测试失败：网络或服务器错误'))
    })
  })
}
