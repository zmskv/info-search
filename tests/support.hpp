#pragma once

#include <Python.h>

#include <filesystem>
#include <initializer_list>
#include <string>
#include <string_view>
#include <vector>
#include <sys/types.h>

namespace tests {
namespace fs = std::filesystem;
extern const fs::path repository;
extern const std::string interpreter;

void require(bool condition, std::string_view message);
void contains(std::string_view text, std::string_view expected);
std::string read(const fs::path &file);
void write(const fs::path &file, std::string_view contents);

class Temporary {
public:
    Temporary();
    ~Temporary();
    Temporary(const Temporary &) = delete;
    Temporary &operator=(const Temporary &) = delete;
    const fs::path &path() const { return directory; }

private:
    fs::path directory;
};

struct CommandResult {
    int status;
    std::string out;
    std::string err;
    void success() const;
};

class Process {
public:
    Process(const fs::path &directory, const std::vector<std::string> &args,
            std::string_view input = "");
    ~Process();
    Process(const Process &) = delete;
    Process &operator=(const Process &) = delete;
    CommandResult wait();
    std::string first_line() const;

private:
    pid_t pid = -1;
    fs::path out;
    fs::path err;
};

CommandResult python(const fs::path &directory, std::vector<std::string> args,
                     std::string_view input = "");

class Value {
public:
    explicit Value(PyObject *object);
    Value(const Value &value);
    Value &operator=(const Value &value);
    ~Value();

    PyObject *raw() const { return object; }
    Value attr(const char *name) const;
    Value get(std::string_view key) const;
    Value get(std::size_t position) const;
    Value call(std::initializer_list<Value> args = {}) const;
    std::string text() const;
    long integer() const;
    double number() const;
    bool truth() const;
    std::size_t size() const;

private:
    PyObject *object;
};

Value string(std::string_view text);
Value integer(long number);
Value dict();
Value json(std::string_view payload);
std::string encode(const Value &value);
void equals(const Value &actual, const Value &expected);
void equals_json(const Value &actual, std::string_view expected);

class Scope {
public:
    Scope();
    explicit Scope(const fs::path &source);
    void set(const char *name, const Value &value);
    Value get(std::string_view name) const;
    void exec(const char *code);
    Value eval(const char *expression) const;

private:
    Value globals;
};

void crawler(std::string_view test);
void analysis(std::string_view test);
void search_cli(std::string_view test);
}  // namespace tests
