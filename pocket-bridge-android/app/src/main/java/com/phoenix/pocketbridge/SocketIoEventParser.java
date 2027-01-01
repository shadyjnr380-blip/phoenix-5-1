package com.phoenix.pocketbridge;

import org.json.JSONArray;
import org.json.JSONException;

/** Parses Engine.IO message frames carrying Socket.IO event packets.
 * Supports namespaces, acknowledgement IDs and binary-event attachment headers.
 */
final class SocketIoEventParser {
    static final class Packet {
        final int type;
        final String namespace;
        final String event;
        final JSONArray data;
        final int attachments;

        Packet(int type, String namespace, String event, JSONArray data, int attachments) {
            this.type = type;
            this.namespace = namespace;
            this.event = event;
            this.data = data;
            this.attachments = attachments;
        }
    }

    private SocketIoEventParser() {}

    static Packet parse(String frame) throws JSONException {
        if (frame == null || frame.length() > 250000 || frame.length() < 3 || frame.charAt(0) != '4') return null;
        char socketType = frame.charAt(1);
        if (socketType != '2' && socketType != '5') return null;
        int type = socketType - '0';
        int cursor = 2;
        int attachments = 0;

        if (type == 5) {
            int start = cursor;
            while (cursor < frame.length() && Character.isDigit(frame.charAt(cursor))) cursor++;
            if (cursor == start || cursor >= frame.length() || frame.charAt(cursor) != '-') return null;
            try { attachments = Integer.parseInt(frame.substring(start, cursor)); }
            catch (NumberFormatException invalid) { return null; }
            if (attachments < 1 || attachments > 16) return null;
            cursor++;
        }

        String namespace = "/";
        if (cursor < frame.length() && frame.charAt(cursor) == '/') {
            int comma = frame.indexOf(',', cursor);
            int json = frame.indexOf('[', cursor);
            if (comma >= 0 && (json < 0 || comma < json)) {
                namespace = frame.substring(cursor, comma);
                cursor = comma + 1;
            } else {
                return null;
            }
        }

        // Optional Socket.IO acknowledgement ID is a run of digits before the JSON array.
        while (cursor < frame.length() && Character.isDigit(frame.charAt(cursor))) cursor++;
        int jsonStart = frame.indexOf('[', cursor);
        if (jsonStart < 0) return null;
        JSONArray data = new JSONArray(frame.substring(jsonStart));
        String event = data.length() > 0 && data.opt(0) instanceof String ? data.optString(0) : "";
        return new Packet(type, namespace, event, data, attachments);
    }
}
