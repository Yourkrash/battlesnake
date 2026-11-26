CXX ?= g++
PYTHON ?= python3

.PHONY: all run test replay docker clean

all: engine/libsnake.so

engine/libsnake.so: engine/engine.cpp
	$(CXX) -O3 -std=c++17 -shared -fPIC $< -o $@

run: all
	$(PYTHON) server.py

test: all
	$(PYTHON) local/arena.py --games 10 --level 2 --think 150

replay: all
	$(PYTHON) local/replay_check.py

docker:
	docker build -t battlesnake .

clean:
	rm -f engine/libsnake.so
