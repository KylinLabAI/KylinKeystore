// JSON-lines conformance runner for the C++ wrapper.
//
// test/runners/conformance.py starts this process once and sends one JSON
// request per line; each request is answered with exactly one JSON response
// line (same protocol as every other language runner):
//
//   {"op":"set","name":"...","value":"..."} -> {"ok":true}
//   {"op":"get","name":"..."}               -> {"ok":true,"value":"..."}
//   {"op":"delete","name":"..."}            -> {"ok":true}
//   {"op":"exists","name":"..."}            -> {"ok":true,"exists":true}
//   {"op":"backend"}                        -> {"ok":true,"backend":"os-keystore"}
//   failure                                 -> {"ok":false,"error":"<code>","message":"..."}
//
// The orchestrator only ever emits a flat object with string values (plus
// `true`/`false` never appears on the request side), so this runner carries a
// deliberately small JSON codec rather than a dependency: string values with
// \" \\ \/ \b \f \n \r \t \uXXXX escapes in, \uXXXX-free UTF-8 out (matching
// Python's json.dumps(ensure_ascii=False)). Values travel only over this pipe;
// the orchestrator compares them by bytes and never prints them.
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <string>

#include "kylinkeystore.hpp"

namespace {

// ---------------------------------------------------------------- JSON parse

// Decode one \uXXXX escape (input points at 'u'). Appends UTF-8 to `out`.
// Handles surrogate pairs; malformed input returns false.
bool decode_u_escape(const std::string &line, std::size_t &i, std::string &out) {
  if (i + 4 >= line.size()) return false;
  unsigned int cp = 0;
  for (int k = 0; k < 4; ++k) {
    char c = line[i + k];
    cp <<= 4;
    if (c >= '0' && c <= '9') cp |= static_cast<unsigned>(c - '0');
    else if (c >= 'a' && c <= 'f') cp |= static_cast<unsigned>(c - 'a' + 10);
    else if (c >= 'A' && c <= 'F') cp |= static_cast<unsigned>(c - 'A' + 10);
    else return false;
  }
  i += 4;
  if (cp >= 0xD800 && cp <= 0xDBFF) {  // high surrogate: needs its low half
    // After `i += 4`, i points at the next char; the low-half escape starts
    // exactly there: `\u` then four hex digits (six characters total).
    if (i + 6 > line.size() || line[i] != '\\' || line[i + 1] != 'u') {
      return false;
    }
    std::size_t j = i + 2;
    unsigned int low = 0;
    for (int k = 0; k < 4; ++k) {
      char c = line[j + k];
      low <<= 4;
      if (c >= '0' && c <= '9') low |= static_cast<unsigned>(c - '0');
      else if (c >= 'a' && c <= 'f') low |= static_cast<unsigned>(c - 'a' + 10);
      else if (c >= 'A' && c <= 'F') low |= static_cast<unsigned>(c - 'A' + 10);
      else return false;
    }
    if (low < 0xDC00 || low > 0xDFFF) return false;
    cp = 0x10000 + ((cp - 0xD800) << 10) + (low - 0xDC00);
    i += 6;
  }
  if (cp < 0x80) {
    out += static_cast<char>(cp);
  } else if (cp < 0x800) {
    out += static_cast<char>(0xC0 | (cp >> 6));
    out += static_cast<char>(0x80 | (cp & 0x3F));
  } else if (cp < 0x10000) {
    out += static_cast<char>(0xE0 | (cp >> 12));
    out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
    out += static_cast<char>(0x80 | (cp & 0x3F));
  } else {
    out += static_cast<char>(0xF0 | (cp >> 18));
    out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
    out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
    out += static_cast<char>(0x80 | (cp & 0x3F));
  }
  return true;
}

// Decode a JSON string body between quotes; `i` starts just after the opening
// quote and ends just after the closing quote.
bool decode_string(const std::string &line, std::size_t &i, std::string &out) {
  while (i < line.size() && line[i] != '"') {
    char c = line[i];
    if (c != '\\') {
      out += c;
      ++i;
      continue;
    }
    ++i;
    if (i >= line.size()) return false;
    char esc = line[i++];
    switch (esc) {
      case '"': out += '"'; break;
      case '\\': out += '\\'; break;
      case '/': out += '/'; break;
      case 'b': out += '\b'; break;
      case 'f': out += '\f'; break;
      case 'n': out += '\n'; break;
      case 'r': out += '\r'; break;
      case 't': out += '\t'; break;
      case 'u':
        if (!decode_u_escape(line, i, out)) return false;
        break;
      default: return false;
    }
  }
  if (i >= line.size()) return false;
  ++i;  // consume the closing quote
  return true;
}

struct Request {
  std::string op;
  std::string name;
  std::string value;
  bool has_value = false;
};

// Parse the fixed flat request schema. Unknown keys are skipped.
bool parse_request(const std::string &line, Request &out, std::string &error) {
  std::size_t i = 0;
  auto skip_ws = [&] {
    while (i < line.size() &&
           (line[i] == ' ' || line[i] == '\t' || line[i] == '\r' ||
            line[i] == '\n')) {
      ++i;
    }
  };
  skip_ws();
  if (i >= line.size() || line[i] != '{') {
    error = "invalid request: expected object";
    return false;
  }
  ++i;
  skip_ws();
  if (i < line.size() && line[i] == '}') return true;
  while (true) {
    skip_ws();
    if (i >= line.size() || line[i] != '"') {
      error = "invalid request: expected key";
      return false;
    }
    std::string key;
    ++i;
    if (!decode_string(line, i, key)) {
      error = "invalid request: bad key";
      return false;
    }
    skip_ws();
    if (i >= line.size() || line[i] != ':') {
      error = "invalid request: expected ':'";
      return false;
    }
    ++i;
    skip_ws();
    if (i >= line.size()) {
      error = "invalid request: expected value";
      return false;
    }
    std::string value;
    if (line[i] == '"') {
      ++i;
      if (!decode_string(line, i, value)) {
        error = "invalid request: bad value";
        return false;
      }
      if (key == "op") out.op = value;
      else if (key == "name") out.name = value;
      else if (key == "value") { out.value = value; out.has_value = true; }
    } else if (line.compare(i, 4, "true") == 0) {
      i += 4;
      value = "true";
    } else if (line.compare(i, 5, "false") == 0) {
      i += 5;
      value = "false";
    } else if (line.compare(i, 4, "null") == 0) {
      i += 4;
      value = "null";
    } else {
      // number or junk: consume until ',' or '}' outside any string
      bool in_string = false;
      bool escaped = false;
      while (i < line.size()) {
        char c = line[i];
        if (in_string) {
          if (escaped) escaped = false;
          else if (c == '\\') escaped = true;
          else if (c == '"') in_string = false;
        } else if (c == '"') {
          in_string = true;
        } else if (c == ',' || c == '}') {
          break;
        }
        ++i;
      }
      if (i >= line.size()) {
        error = "invalid request: truncated value";
        return false;
      }
      value = line.substr(0, i);  // unknown scalar; not used
    }
    skip_ws();
    if (i < line.size() && line[i] == ',') {
      ++i;
      continue;
    }
    if (i < line.size() && line[i] == '}') return true;
    error = "invalid request: expected ',' or '}'";
    return false;
  }
}

// ---------------------------------------------------------------- JSON build

std::string json_escape(const std::string &raw) {
  std::string out;
  out.reserve(raw.size() + 8);
  for (unsigned char c : raw) {
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\b': out += "\\b"; break;
      case '\f': out += "\\f"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if (c < 0x20) {
          char buf[8];
          std::snprintf(buf, sizeof(buf), "\\u%04x", c);
          out += buf;
        } else {
          out += static_cast<char>(c);
        }
    }
  }
  return out;
}

std::string ok_object(const std::string &body) {
  return "{\"ok\":true" + body + "}";
}

std::string fail_object(const std::string &code, const std::string &message) {
  return "{\"ok\":false,\"error\":\"" + json_escape(code) +
         "\",\"message\":\"" + json_escape(message) + "\"}";
}

std::string handle(const Request &request) {
  try {
    if (request.op == "set") {
      kylinkeystore::set(request.name, request.value);
      return ok_object("");
    }
    if (request.op == "get") {
      auto secret = kylinkeystore::get(request.name);
      return ok_object(",\"value\":\"" + json_escape(secret.expose()) + "\"");
    }
    if (request.op == "delete") {
      kylinkeystore::remove(request.name);
      return ok_object("");
    }
    if (request.op == "exists") {
      return ok_object(std::string(",\"exists\":") +
                       (kylinkeystore::exists(request.name) ? "true" : "false"));
    }
    if (request.op == "backend") {
      return ok_object(",\"backend\":\"" +
                       json_escape(kylinkeystore::backend_name()) + "\"");
    }
    return fail_object("invalid_arg", "unknown op: " + request.op);
  } catch (const kylinkeystore::Error &error) {
    return fail_object(error.code(), error.what());
  } catch (const std::exception &error) {
    return fail_object("other", std::string("std::exception: ") + error.what());
  }
}

}  // namespace

int main() {
  // Byte-oriented stdio: the RPC is UTF-8 by contract; no locale mangling.
  std::ios::sync_with_stdio(false);
  std::string line;
  while (std::getline(std::cin, line)) {
    if (!line.empty() && line.back() == '\r') line.pop_back();
    if (line.empty()) continue;
    std::string response;
    Request request;
    std::string error;
    if (parse_request(line, request, error)) {
      response = handle(request);
    } else {
      response = fail_object("invalid_arg", error);
    }
    std::cout << response << '\n';
    std::cout.flush();
  }
  return 0;
}
