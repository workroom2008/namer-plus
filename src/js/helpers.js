import $ from 'jquery'
import { Tooltip } from 'bootstrap'
import DataTable from "datatables.net"

export class Helpers {
  static #table
  static #queueSize = '0'

  static getProgressBar () {
    return '<div class="progress"><div id="progressBar" class="progress-bar progress-bar-striped progress-bar-animated" role="progressbar" aria-valuenow="0" aria-valuemin="0" aria-valuemax="100"></div></div>'
  }

  static refreshFiles (selector, tableButtons, target = 'files') {
    selector.html(Helpers.getProgressBar())

    let url
    switch (target) {
      case 'queue':
        url = 'get_queued'
        break
      default:
        url = 'get_files'
    }

    Helpers.request(`./api/v1/${url}`, null, function (data) {
      Helpers.render('failedFiles', data, selector, function (selector) {
        Helpers.setTableSort(selector, tableButtons)
      })
    })
  }

  static removeRow (selector, paging = false) {
    Helpers.#table
      .row(selector.parents('tr'))
      .remove()
      .draw(paging)
  }

  static setTableSort (selector, tableButtons) {
    if (!selector || $(selector).children('table').length === 0) {
      return
    }
    Helpers.#table = new DataTable($(selector).children('table'), {
      stateSave: true,
      stateSaveCallback: function (settings, data) {
        localStorage.setItem('DataTables_' + settings.sInstance, JSON.stringify(data))
      },
      stateLoadCallback: function (settings) {
        return JSON.parse(localStorage.getItem('DataTables_' + settings.sInstance))
      },
      responsive: true,
      fixedHeader: true,
      language: {
        search: '搜索：',
        lengthMenu: '每页显示 _MENU_ 条',
        info: '显示第 _START_ 至 _END_ 条，共 _TOTAL_ 条',
        infoEmpty: '暂无数据',
        infoFiltered: '（从 _MAX_ 条中筛选）',
        zeroRecords: '没有找到匹配的记录',
        emptyTable: '暂无数据',
        loadingRecords: '加载中…',
        processing: '处理中…',
        paginate: {
          first: '首页',
          last: '末页',
          next: '下一页',
          previous: '上一页'
        },
        aria: {
          sortAscending: '：升序排列',
          sortDescending: '：降序排列'
        },
        buttons: {
          colvis: '列显示'
        }
      },
      colReorder: {
        fixedColumnsRight: 1
      },
      buttons: [
        {
          extend: 'colvis',
          columns: ':not(.noVis)',
          text: '<i class="bi bi-table"></i>',
          titleAttr: '列显示切换'
        }
      ]
    })

    tableButtons.empty()
    Helpers.#table.buttons().container().appendTo(tableButtons)
  }

  static render (template, res, selector, afterRender = null) {
    const data = {
      template,
      data: res,
      url: new URL(window.document.URL).pathname
    }

    Helpers.request('./api/v1/render', data, function (data) {
      selector.html(data.response)
      afterRender?.(selector)
    })
  }

  static request (url, data, success = null, error = null) {
    const progressBar = $('#progressBar')

    $.ajax({
      xhr: function () {
        const xhr = new window.XMLHttpRequest()
        xhr.addEventListener('progress', function (evt) {
          if (evt.lengthComputable) {
            const percentComplete = Math.ceil(evt.loaded / evt.total * 100)
            if (progressBar) {
              progressBar.width(percentComplete + '%')
            }
          }
        }, false)

        return xhr
      },
      url,
      type: 'POST',
      data: JSON.stringify(data, null, 0),
      contentType: 'application/json',
      dataType: 'json',
      success,
      error
    })
  }

  static initTooltips (selector) {
    const tooltips = selector.find('[data-bs-toggle="tooltip"]')
    tooltips.each(function (index, element) {
      new Tooltip(element, {
        boundary: selector[0]
      })
    })
  }

  static updateQueueSize (selector) {
    Helpers.request('./api/v1/get_queue', null, function (data) {
      if (Helpers.#queueSize !== data) {
        Helpers.#queueSize = data
        selector.html(data)
      }
    })
  }
}
