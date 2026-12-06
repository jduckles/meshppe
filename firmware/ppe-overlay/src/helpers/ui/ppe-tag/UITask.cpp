#include "UITask.h"
#include <string.h>

void UITask::begin(DisplayDriver* display, SensorManager* sensors, NodePrefs* node_prefs, MultiSerialInterface* serial,
                   BaseChatMesh* mesh, uint32_t ble_pin, const char* ver, const char* build_date) {
  CompanionUITask::begin(display, sensors, node_prefs, serial, mesh, ble_pin, ver, build_date);
  _ppe_sensors = sensors;
  _ppe_mesh = mesh;
  node_prefs->advert_loc_policy = ADVERT_LOC_NONE;   // never put location in clear-text adverts
  _ppe_next_pos = millis() + 30000;
}

void UITask::ppeSendPos() {
  ChannelDetails ch;
  if (!_ppe_mesh->getChannel(PPE_CHANNEL_IDX, ch)) return;
  int32_t lat = (int32_t)(_ppe_sensors->node_lat * 1e6);
  int32_t lon = (int32_t)(_ppe_sensors->node_lon * 1e6);
  uint16_t mv = getBattMilliVolts();
  uint8_t buf[12];
  memcpy(&buf[0], &lat, 4);
  memcpy(&buf[4], &lon, 4);
  memcpy(&buf[8], &mv, 2);
  buf[10] = 0;  // mode: parked (placeholder)
  buf[11] = 0;  // flags
  _ppe_mesh->sendGroupData(ch.channel, NULL, 0, PPE_DATA_TYPE_POS, buf, sizeof(buf));
}

void UITask::ppeSendSos() {
  ChannelDetails ch;
  if (!_ppe_mesh->getChannel(PPE_CHANNEL_IDX, ch)) return;
  uint8_t flag = 1;
  _ppe_mesh->sendGroupData(ch.channel, NULL, 0, PPE_DATA_TYPE_SOS, &flag, 1);   // for the base
  char text[96];                                                               // for people on the app
  int n = snprintf(text, sizeof(text), "SOS %.5f,%.5f", _ppe_sensors->node_lat, _ppe_sensors->node_lon);
  _ppe_mesh->sendGroupMessage(_ppe_mesh->getRTCClock()->getCurrentTime(), ch.channel, "PPE", text, n);
  notify(UIEventType::ack);
}

void UITask::onChannelDataRecv(mesh::Packet *pkt, const mesh::GroupChannel &channel, uint16_t data_type,
                               const uint8_t *data, size_t data_len) {
  CompanionUITask::onChannelDataRecv(pkt, channel, data_type, data, data_len);
  if (data_type == PPE_DATA_TYPE_POLL) _ppe_poll_pending = true;  // answer from loop(), not inside the callback
}

void UITask::loop() {
  CompanionUITask::loop();
  if (_ppe_poll_pending || millis() >= _ppe_next_pos) {
    _ppe_poll_pending = false;
    _ppe_next_pos = millis() + PPE_POS_INTERVAL_SECS * 1000UL;
    ppeSendPos();
  }
}
