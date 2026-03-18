import sys
import serial
import serial.tools.list_ports
import numpy as np
from datetime import datetime
from collections import deque
from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *
import pyqtgraph as pg
from threading import Thread
import queue


class SerialThread(QThread):
    """串口读取线程"""
    data_received = pyqtSignal(dict)  # 发送数据信号
    error_occurred = pyqtSignal(str)  # 错误信号

    def __init__(self):
        super().__init__()
        self.serial_port = None
        self.is_running = False
        self.data_queue = queue.Queue()

    def connect_serial(self, port, baudrate=115200):
        """连接串口"""
        try:
            self.serial_port = serial.Serial(
                port=port,
                baudrate=baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.1
            )
            self.is_running = True
            return True, f"成功连接到 {port}"
        except Exception as e:
            return False, f"连接失败: {str(e)}"

    def disconnect_serial(self):
        """断开串口"""
        self.is_running = False
        if self.serial_port and self.serial_port.is_open:
            self.serial_port.close()

    def run(self):
        """线程运行函数"""
        while self.is_running:
            try:
                if self.serial_port and self.serial_port.is_open:
                    # 读取一行数据
                    line = self.serial_port.readline().decode('utf-8', errors='ignore').strip()
                    if line:
                        self.parse_data(line)
                else:
                    self.msleep(100)
            except Exception as e:
                self.error_occurred.emit(f"读取错误: {str(e)}")
                self.is_running = False

    def parse_data(self, line):
        """解析报文数据"""
        try:
            # 解析 $DEPM, <压力>, <温度>, <深度>
            if line.startswith('$DEPM'):
                parts = line.split(',')
                if len(parts) >= 4:
                    pressure = float(parts[1])  # 压力
                    temperature = float(parts[2]) / 100  # 温度
                    depth = float(parts[3]) / 10  # 深度

                    # 计算相对深度（假设初始深度为0）
                    timestamp = QDateTime.currentDateTime().toMSecsSinceEpoch()

                    data = {
                        'timestamp': timestamp,
                        'pressure': pressure,
                        'temperature': temperature,
                        'depth': depth
                    }

                    # 发送数据信号
                    self.data_received.emit(data)

        except Exception as e:
            self.error_occurred.emit(f"解析错误: {str(e)}")


class DepthMonitorWindow(QMainWindow):
    """深度监测主窗口"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("深度计实时监测系统")
        self.setGeometry(100, 100, 1200, 800)

        # 数据存储
        self.max_data_points = 1000  # 最大显示点数
        self.timestamps = deque(maxlen=self.max_data_points)
        self.depth_data = deque(maxlen=self.max_data_points)
        self.pressure_data = deque(maxlen=self.max_data_points)
        self.temp_data = deque(maxlen=self.max_data_points)

        # 统计信息
        self.stats = {
            'depth_mean': 0,
            'depth_std': 0,
            'depth_min': 0,
            'depth_max': 0,
            'pressure_mean': 0,
            'temp_mean': 0,
            'sample_count': 0
        }

        self.init_ui()
        self.init_serial()

    def init_ui(self):
        """初始化用户界面"""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)

        # 顶部控制栏
        control_layout = QHBoxLayout()

        # 串口选择
        control_layout.addWidget(QLabel("串口:"))
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(100)
        control_layout.addWidget(self.port_combo)

        # 波特率
        control_layout.addWidget(QLabel("波特率:"))
        self.baud_combo = QComboBox()
        self.baud_combo.addItems(['9600', '19200', '38400', '115200'])
        self.baud_combo.setCurrentText('115200')
        control_layout.addWidget(self.baud_combo)

        # 连接按钮
        self.connect_btn = QPushButton("连接")
        self.connect_btn.clicked.connect(self.toggle_connection)
        self.connect_btn.setStyleSheet("background-color: #4CAF50; color: white;")
        control_layout.addWidget(self.connect_btn)

        # 刷新串口按钮
        self.refresh_btn = QPushButton("刷新串口")
        self.refresh_btn.clicked.connect(self.refresh_ports)
        control_layout.addWidget(self.refresh_btn)

        # 清除数据按钮
        self.clear_btn = QPushButton("清除数据")
        self.clear_btn.clicked.connect(self.clear_data)
        control_layout.addWidget(self.clear_btn)

        control_layout.addStretch()

        # 实时数据显示
        self.status_label = QLabel("状态: 未连接")
        control_layout.addWidget(self.status_label)

        main_layout.addLayout(control_layout)

        # 创建图表区域
        charts_widget = QWidget()
        charts_layout = QHBoxLayout(charts_widget)

        # 左侧：深度曲线
        self.depth_plot = pg.PlotWidget(title="实时深度曲线")
        self.depth_plot.setLabel('left', '深度', units='mm')
        self.depth_plot.setLabel('bottom', '时间', units='s')
        self.depth_plot.showGrid(x=True, y=True)
        self.depth_curve = self.depth_plot.plot(pen=pg.mkPen(color='b', width=2))
        charts_layout.addWidget(self.depth_plot, stretch=2)

        # 右侧：压力曲线和温度曲线
        right_charts = QWidget()
        right_layout = QVBoxLayout(right_charts)

        # 压力曲线
        self.pressure_plot = pg.PlotWidget(title="实时压力")
        self.pressure_plot.setLabel('left', '压力', units='pa')
        self.pressure_plot.setLabel('bottom', '时间', units='s')
        self.pressure_plot.showGrid(x=True, y=True)
        self.pressure_curve = self.pressure_plot.plot(pen=pg.mkPen(color='r', width=2))
        right_layout.addWidget(self.pressure_plot)

        # 温度曲线
        self.temp_plot = pg.PlotWidget(title="实时温度")
        self.temp_plot.setLabel('left', '温度', units='°C')
        self.temp_plot.setLabel('bottom', '时间', units='s')
        self.temp_plot.showGrid(x=True, y=True)
        self.temp_curve = self.temp_plot.plot(pen=pg.mkPen(color='g', width=2))
        right_layout.addWidget(self.temp_plot)

        charts_layout.addWidget(right_charts, stretch=1)
        main_layout.addWidget(charts_widget, stretch=3)


        # 底部统计信息面板
        stats_group = QGroupBox("统计信息")
        stats_layout = QGridLayout()

        self.stats_labels = {
            'sample_count': QLabel("采样数: 0"),
            'depth_mean': QLabel("深度均值: 0.00 mm"),
            'depth_std': QLabel("深度标准差: 0.00 mm"),
            'depth_min': QLabel("最小深度: 0.00 mm"),
            'depth_max': QLabel("最大深度: 0.00 mm"),
            'pressure_mean': QLabel("压力均值: 0.00 pa"),
            'temp_mean': QLabel("温度均值: 0.00 °C"),
            'drift_rate': QLabel("漂移率: 0.00 mm/s")
        }

        row = 0
        col = 0
        for key, label in self.stats_labels.items():
            stats_layout.addWidget(label, row, col)
            col += 1
            if col > 3:
                col = 0
                row += 1

        stats_group.setLayout(stats_layout)
        main_layout.addWidget(stats_group)

        # 初始化时间基准
        self.start_time = QDateTime.currentDateTime().toMSecsSinceEpoch()

        # 刷新串口列表
        self.refresh_ports()

    def init_serial(self):
        """初始化串口线程"""
        self.serial_thread = SerialThread()
        self.serial_thread.data_received.connect(self.update_data)
        self.serial_thread.error_occurred.connect(self.handle_error)

    def refresh_ports(self):
        """刷新可用串口列表"""
        self.port_combo.clear()
        ports = serial.tools.list_ports.comports()
        for port in ports:
            self.port_combo.addItem(f"{port.device} - {port.description}")
        if ports:
            self.port_combo.setCurrentIndex(0)

    def toggle_connection(self):
        """切换连接状态"""
        if self.serial_thread.is_running:
            # 断开连接
            self.serial_thread.disconnect_serial()
            self.serial_thread.quit()
            self.serial_thread.wait()
            self.connect_btn.setText("连接")
            self.connect_btn.setStyleSheet("background-color: #4CAF50; color: white;")
            self.status_label.setText("状态: 未连接")
        else:
            # 连接串口
            port_text = self.port_combo.currentText()
            port = port_text.split(' - ')[0] if ' - ' in port_text else port_text
            baudrate = int(self.baud_combo.currentText())

            success, message = self.serial_thread.connect_serial(port, baudrate)
            if success:
                self.serial_thread.start()
                self.connect_btn.setText("断开")
                self.connect_btn.setStyleSheet("background-color: #f44336; color: white;")
                self.status_label.setText(f"状态: 已连接 ({port})")
                self.start_time = QDateTime.currentDateTime().toMSecsSinceEpoch()
                self.clear_data()
            else:
                QMessageBox.warning(self, "连接错误", message)

    def update_data(self, data):
        """更新实时数据"""
        # 计算相对时间（秒）
        elapsed_time = (data['timestamp'] - self.start_time) / 1000.0

        # 存储数据
        self.timestamps.append(elapsed_time)
        self.depth_data.append(data['depth'])
        self.pressure_data.append(data['pressure'])
        self.temp_data.append(data['temperature'])

        # 更新曲线
        if len(self.timestamps) > 1:
            self.depth_curve.setData(list(self.timestamps), list(self.depth_data))
            self.pressure_curve.setData(list(self.timestamps), list(self.pressure_data))
            self.temp_curve.setData(list(self.timestamps), list(self.temp_data))

            # 自动调整坐标轴范围
            self.depth_plot.autoRange()
            self.pressure_plot.autoRange()
            self.temp_plot.autoRange()

        # 更新统计信息
        self.update_statistics()

    def update_statistics(self):
        """更新统计信息"""
        if len(self.depth_data) > 0:
            depth_array = np.array(self.depth_data)
            pressure_array = np.array(self.pressure_data)
            temp_array = np.array(self.temp_data)

            self.stats['sample_count'] = len(depth_array)
            self.stats['depth_mean'] = np.mean(depth_array)
            self.stats['depth_std'] = np.std(depth_array)
            self.stats['depth_min'] = np.min(depth_array)
            self.stats['depth_max'] = np.max(depth_array)
            self.stats['pressure_mean'] = np.mean(pressure_array)
            self.stats['temp_mean'] = np.mean(temp_array)

            # 计算漂移率（线性拟合的斜率）
            if len(self.timestamps) > 10:
                t = np.array(list(self.timestamps))[-50:]  # 使用最近50个点
                d = np.array(list(self.depth_data))[-50:]
                if len(t) > 1:
                    try:
                        slope = np.polyfit(t, d, 1)[0]  # 斜率
                        self.stats['drift_rate'] = slope  # 转换为 mm/s
                    except:
                        self.stats['drift_rate'] = 0

            # 更新显示
            self.stats_labels['sample_count'].setText(f"采样数: {self.stats['sample_count']}")
            self.stats_labels['depth_mean'].setText(f"深度均值: {self.stats['depth_mean']:.3f} mm")
            self.stats_labels['depth_std'].setText(f"深度标准差: {self.stats['depth_std']:.3f} mm")
            self.stats_labels['depth_min'].setText(f"最小深度: {self.stats['depth_min']:.3f} mm")
            self.stats_labels['depth_max'].setText(f"最大深度: {self.stats['depth_max']:.3f} mm")
            self.stats_labels['pressure_mean'].setText(f"压力均值: {self.stats['pressure_mean']:.1f} pa")
            self.stats_labels['temp_mean'].setText(f"温度均值: {self.stats['temp_mean']:.2f} °C")
            self.stats_labels['drift_rate'].setText(f"漂移率: {self.stats.get('drift_rate', 0):.3f} mm/s")

    def handle_error(self, error_msg):
        """处理错误信息"""
        QMessageBox.warning(self, "串口错误", error_msg)
        self.status_label.setText(f"错误: {error_msg}")

    def clear_data(self):
        """清除数据"""
        self.timestamps.clear()
        self.depth_data.clear()
        self.pressure_data.clear()
        self.temp_data.clear()

        # 清空曲线
        # self.depth_curve.clear()
        # self.pressure_curve.clear()
        # self.temp_curve.clear()
        self.depth_curve.setData([], [])  # 设置为空数据
        self.pressure_curve.setData([], [])
        self.temp_curve.setData([], [])

        # 3. 重置图表的视图范围
        self.depth_plot.autoRange()  # 重置自动范围
        self.depth_plot.setLimits(xMin=None, xMax=None, yMin=None, yMax=None)  # 清除限制

        self.pressure_plot.autoRange()
        self.pressure_plot.setLimits(xMin=None, xMax=None, yMin=None, yMax=None)

        self.temp_plot.autoRange()
        self.temp_plot.setLimits(xMin=None, xMax=None, yMin=None, yMax=None)


        # 重置时间基准
        self.start_time = QDateTime.currentDateTime().toMSecsSinceEpoch()

        # 重置统计信息
        self.update_statistics()

        # 6. 强制重绘
        self.depth_plot.repaint()
        self.pressure_plot.repaint()
        self.temp_plot.repaint()

    def closeEvent(self, event):
        """关闭窗口事件"""
        if self.serial_thread.is_running:
            self.serial_thread.disconnect_serial()
            self.serial_thread.quit()
            self.serial_thread.wait()
        event.accept()


def main():
    app = QApplication(sys.argv)

    # 设置应用程序样式
    app.setStyle('Fusion')

    # 设置调色板
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(53, 53, 53))
    palette.setColor(QPalette.WindowText, Qt.white)
    palette.setColor(QPalette.Base, QColor(25, 25, 25))
    palette.setColor(QPalette.AlternateBase, QColor(53, 53, 53))
    palette.setColor(QPalette.ToolTipBase, Qt.white)
    palette.setColor(QPalette.ToolTipText, Qt.white)
    palette.setColor(QPalette.Text, Qt.white)
    palette.setColor(QPalette.Button, QColor(53, 53, 53))
    palette.setColor(QPalette.ButtonText, Qt.white)
    palette.setColor(QPalette.BrightText, Qt.red)
    palette.setColor(QPalette.Link, QColor(42, 130, 218))
    palette.setColor(QPalette.Highlight, QColor(42, 130, 218))
    palette.setColor(QPalette.HighlightedText, Qt.black)
    app.setPalette(palette)

    window = DepthMonitorWindow()
    window.show()

    sys.exit(app.exec_())


if __name__ == '__main__':
    main()